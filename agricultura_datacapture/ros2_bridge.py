import os
import re
import csv
import json
import time
import uuid
import socket
import struct
import threading
from datetime import datetime

try:
    import ifaddr
except ImportError:
    ifaddr = None

try:
    import rclpy
    from rclpy.node import Node
    from rclpy.executors import MultiThreadedExecutor
    from rclpy.qos import (
        QoSProfile,
        ReliabilityPolicy,
        DurabilityPolicy,
        HistoryPolicy,
    )
    from rosidl_runtime_py.utilities import get_message
    from rosidl_runtime_py.convert import message_to_ordereddict
    from sensor_msgs.msg import Image
    from std_msgs.msg import String
    from std_srvs.srv import Trigger
    ROS2_AVAILABLE = True
except ImportError:
    rclpy = None
    Node = object
    MultiThreadedExecutor = None
    QoSProfile = None
    ReliabilityPolicy = None
    DurabilityPolicy = None
    HistoryPolicy = None
    get_message = None
    message_to_ordereddict = None
    Image = None
    String = None
    Trigger = None
    ROS2_AVAILABLE = False


MAX_SEQUENCE_LEN = 256


def _detect_local_ip() -> str:
    """Detect the primary local IPv4 address of the host/container."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(('8.8.8.8', 80))
        ip = sock.getsockname()[0]
        sock.close()
        if ip:
            return ip
    except Exception:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip:
            return ip
    except Exception:
        pass
    return '127.0.0.1'


def sanitize_topic_name(topic: str) -> str:
    """Convert a ROS 2 topic name (e.g., /gps/fix) into a filename- and column-safe identifier."""
    cleaned = topic.strip().lstrip('/')
    cleaned = re.sub(r'[^a-zA-Z0-9]+', '_', cleaned)
    return cleaned.strip('_') or 'topic'


def _convert_value(val):
    """Recursively convert ROS 2 message field values into native JSON-serializable types."""
    if val is None or isinstance(val, (bool, int, float, str)):
        return val
    if isinstance(val, (bytes, bytearray)):
        length = len(val)
        if length > MAX_SEQUENCE_LEN:
            return {
                '_truncated': True,
                'length': length,
                'sample': list(val[:16]),
            }
        return list(val)
    if isinstance(val, dict):
        return {str(k): _convert_value(v) for k, v in val.items()}
    if hasattr(val, 'tolist') and callable(val.tolist):
        seq = val.tolist()
        if isinstance(seq, list) and len(seq) > MAX_SEQUENCE_LEN:
            return {
                '_truncated': True,
                'length': len(seq),
                'sample': [_convert_value(x) for x in seq[:16]],
            }
        return _convert_value(seq)
    if isinstance(val, (list, tuple)):
        length = len(val)
        if length > MAX_SEQUENCE_LEN:
            return {
                '_truncated': True,
                'length': length,
                'sample': [_convert_value(x) for x in val[:16]],
            }
        return [_convert_value(x) for x in val]
    if hasattr(val, 'get_fields_and_field_types'):
        return ros_msg_to_dict(val)
    return str(val)


def ros_msg_to_dict(msg) -> dict:
    """
    Convert a ROS 2 message (or dict/OrderedDict) into a plain Python dictionary.
    Truncates large arrays (>256 elements) such as images or point clouds to preserve 30 FPS throughput.
    """
    if msg is None:
        return {}
    if isinstance(msg, dict):
        return _convert_value(msg)
    if ROS2_AVAILABLE and message_to_ordereddict is not None:
        try:
            ordered = message_to_ordereddict(msg)
            return _convert_value(dict(ordered))
        except Exception:
            pass
    if hasattr(msg, 'get_fields_and_field_types'):
        result = {}
        for field_name in msg.get_fields_and_field_types().keys():
            result[field_name] = _convert_value(getattr(msg, field_name, None))
        return result
    return {'value': _convert_value(msg)}


def extract_msg_header_stamp_ns(msg_dict: dict):
    """Extract header.stamp in nanoseconds when the message carries a std_msgs/Header."""
    if not isinstance(msg_dict, dict):
        return None
    header = msg_dict.get('header')
    if not isinstance(header, dict):
        return None
    stamp = header.get('stamp')
    if not isinstance(stamp, dict):
        return None
    sec = stamp.get('sec')
    nanosec = stamp.get('nanosec')
    if isinstance(sec, (int, float)) and isinstance(nanosec, (int, float)):
        return int(sec) * 1_000_000_000 + int(nanosec)
    return None


def flatten_dict(d: dict, parent_key: str = '', max_keys: int = 64) -> dict:
    """
    Flatten nested dictionaries using dot notation (e.g., linear.x, status.status).
    Lists are serialized as compact JSON and column count is capped at max_keys.
    """
    items = {}

    def _walk(obj, prefix):
        if len(items) >= max_keys:
            return
        if isinstance(obj, dict):
            if '_truncated' in obj and obj.get('_truncated') is True:
                items[prefix or 'data'] = json.dumps(obj, ensure_ascii=False, separators=(',', ':'))
                return
            for k, v in obj.items():
                if len(items) >= max_keys:
                    break
                new_key = f'{prefix}.{k}' if prefix else str(k)
                if isinstance(v, dict):
                    _walk(v, new_key)
                elif isinstance(v, list):
                    items[new_key] = json.dumps(v, ensure_ascii=False, separators=(',', ':'))
                else:
                    items[new_key] = v
        elif isinstance(obj, list):
            items[prefix or 'data'] = json.dumps(obj, ensure_ascii=False, separators=(',', ':'))
        else:
            items[prefix or 'value'] = obj

    _walk(d, parent_key)
    return items


class ROS2TopicBridge:
    """
    ROS 2 Jazzy bridge for dynamic network topic discovery (with RTPS SPDP IP resolution),
    live message inspection, and frame-synchronized recording with RealSense D435 streams.
    """

    INTERNAL_TOPICS = {'/rosout', '/parameter_events', '/datacapture/status'}

    def __init__(self):
        self.available = ROS2_AVAILABLE
        self.domain_id = int(os.environ.get('ROS_DOMAIN_ID', '0') or '0')
        self.discovery_range = os.environ.get('ROS_AUTOMATIC_DISCOVERY_RANGE', 'SUBNET')
        self.rmw_implementation = os.environ.get('RMW_IMPLEMENTATION', 'default')

        self._local_ip = _detect_local_ip()
        self._own_gid_prefix = None
        self._own_host_prefix = None
        self._guid_to_ip = {}
        self._spdp_stop = threading.Event()
        self._spdp_thread = None
        self._spdp_sock = None

        self._started = False
        self._owns_rclpy = False
        self.node = None
        self.executor = None
        self.spin_thread = None
        self.recorder_ref = None
        self.status_pub = None
        self.status_timer = None
        self.srv_start = None
        self.srv_stop = None

        self._lock = threading.Lock()
        self._previews = {}
        self._camera_subs = []
        self._camera_lock = threading.Lock()
        self._recording_active = False
        self._current_frame_index = 0
        self._recording_start_time = 0.0
        self._subscriptions = {}
        self._topic_files = {}
        self._topic_writers = {}
        self._topic_flat_keys = {}
        self._topic_types = {}
        self._topic_msg_counts = {}
        self._latest_by_topic = {}
        self._sync_file = None
        self._sync_writer = None
        self._active_topics_order = []
        self._created_filenames = []

    def _start_spdp_listener(self):
        """
        Passively listen for RTPS SPDP multicast packets (239.255.0.1:7400+250*domain)
        to map each ROS 2 participant's 12-byte GuidPrefix to its actual IPv4 address.
        """
        if self._spdp_thread is not None and self._spdp_thread.is_alive():
            return

        port = 7400 + 250 * self.domain_id
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            # Do not set SO_REUSEPORT: on Linux it load-balances packets across sockets and would steal
            # SPDP discovery packets from DDS. Binding to the multicast group delivers a copy to all sockets.
            try:
                sock.bind(('239.255.0.1', port))
            except OSError:
                sock.bind(('', port))

            # Join RTPS multicast group on INADDR_ANY
            try:
                mreq = struct.pack('4sl', socket.inet_aton('239.255.0.1'), socket.INADDR_ANY)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            except OSError:
                pass

            # Also join on all non-loopback IPv4 interfaces when ifaddr is available
            if ifaddr is not None:
                try:
                    for adapter in ifaddr.get_adapters():
                        for ip_obj in adapter.ips:
                            if ip_obj.is_IPv4 and isinstance(ip_obj.ip, str) and not ip_obj.ip.startswith('127.'):
                                try:
                                    mreq_if = socket.inet_aton('239.255.0.1') + socket.inet_aton(ip_obj.ip)
                                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq_if)
                                except OSError:
                                    pass
                except Exception:
                    pass

            sock.settimeout(0.5)
            self._spdp_sock = sock
            self._spdp_stop.clear()
            self._spdp_thread = threading.Thread(target=self._spdp_listener_loop, daemon=True)
            self._spdp_thread.start()
        except Exception as e:
            print(f'[WARN] Could not start RTPS SPDP listener for IP resolution on port {port}: {e}')

    def _spdp_listener_loop(self):
        sock = self._spdp_sock
        while not self._spdp_stop.is_set() and sock is not None:
            try:
                data, addr = sock.recvfrom(8192)
                if len(data) >= 20 and data[:4] == b'RTPS':
                    prefix_hex = data[8:20].hex()
                    src_ip = addr[0]
                    if src_ip == '127.0.0.1':
                        src_ip = self._local_ip
                    with self._lock:
                        self._guid_to_ip[prefix_hex] = src_ip
            except socket.timeout:
                continue
            except OSError:
                break
            except Exception:
                continue

    def _resolve_publisher_ip(self, endpoint_gid) -> str:
        """Resolve the publisher IP address from the 12-byte GuidPrefix of endpoint_gid."""
        try:
            prefix_hex = bytes(endpoint_gid[:12]).hex()
        except Exception:
            return ''

        with self._lock:
            matched = self._guid_to_ip.get(prefix_hex)
            if matched:
                return matched

        if self._own_gid_prefix and prefix_hex == self._own_gid_prefix:
            return self._local_ip
        if (prefix_hex.startswith('010f') or prefix_hex.startswith('0110')) and self._own_host_prefix and prefix_hex[:8] == self._own_host_prefix:
            return self._local_ip
        return ''

    def start(self, recorder_ref=None, node_name: str = 'agricultura_datacapture', cli_args=None) -> bool:
        """Initialize the ROS 2 Jazzy node, SPDP IP listener, parameters, status publisher, and services."""
        self.recorder_ref = recorder_ref
        if not ROS2_AVAILABLE:
            print('[WARN] rclpy not found in this environment; ROS 2 plugin running in offline mode.')
            return False
        if self._started:
            return True

        try:
            # Start SPDP listener before creating the node to capture initial discovery replies
            self._start_spdp_listener()

            if not rclpy.ok():
                rclpy.init(args=cli_args)
                self._owns_rclpy = True

            self.node = rclpy.create_node(node_name)
            self.node.declare_parameter('host', os.environ.get('DATACAPTURE_HOST', '0.0.0.0'))
            self.node.declare_parameter('port', int(os.environ.get('DATACAPTURE_PORT', '8014')))
            self.node.declare_parameter('capture_folder', os.environ.get('DATACAPTURE_FOLDER', 'captures'))
            self.node.declare_parameter(
                'simulate_camera',
                str(os.environ.get('SIMULATE_CAMERA', 'false')).strip().lower() in ('1', 'true', 'yes', 'on')
            )
            self.node.declare_parameter('camera_source', os.environ.get('CAMERA_SOURCE', 'auto'))
            self.node.declare_parameter('ros_color_topic', os.environ.get('ROS_COLOR_TOPIC', '/camera/camera/color/image_raw'))
            self.node.declare_parameter('ros_depth_aligned_topic', os.environ.get('ROS_DEPTH_ALIGNED_TOPIC', '/camera/camera/aligned_depth_to_color/image_raw'))
            self.node.declare_parameter('ros_depth_raw_topic', os.environ.get('ROS_DEPTH_RAW_TOPIC', '/camera/camera/depth/image_rect_raw'))

            self.status_pub = self.node.create_publisher(String, '/datacapture/status', 10)
            try:
                pub_infos = self.node.get_publishers_info_by_topic('/datacapture/status')
                if pub_infos:
                    own_hex = bytes(pub_infos[0].endpoint_gid[:12]).hex()
                    self._own_gid_prefix = own_hex
                    self._own_host_prefix = own_hex[:8]
            except Exception:
                pass

            self.status_timer = self.node.create_timer(1.0, self._publish_status)

            self.srv_start = self.node.create_service(
                Trigger, '/datacapture/start_recording', self._handle_start_service
            )
            self.srv_stop = self.node.create_service(
                Trigger, '/datacapture/stop_recording', self._handle_stop_service
            )

            self.executor = MultiThreadedExecutor(num_threads=4)
            self.executor.add_node(self.node)
            self.spin_thread = threading.Thread(target=self._spin_loop, daemon=True)
            self.spin_thread.start()
            self._started = True

            print(
                f"[INFO] ROS 2 Jazzy plugin started (node={node_name}, IP={self._local_ip}, "
                f"ROS_DOMAIN_ID={self.domain_id}, DISCOVERY={self.discovery_range}, "
                f"RMW={self.rmw_implementation})."
            )
            return True
        except Exception as e:
            print(f'[ERROR] Failed to start ROS 2 Jazzy node: {e}')
            self._started = False
            return False

    def _spin_loop(self):
        """Keep executor spinning; restart if cross-thread subscription destruction interrupts spin."""
        while self._started and self.executor is not None:
            try:
                self.executor.spin()
                break
            except Exception as e:
                if not self._started:
                    break
                print(f'[WARN] ROS 2 executor restarted after error: {e}')
                time.sleep(0.2)

    def get_ros_params(self) -> dict:
        """Read declared ROS 2 parameters with fallback to environment variables."""
        defaults = {
            'host': os.environ.get('DATACAPTURE_HOST', '0.0.0.0'),
            'port': int(os.environ.get('DATACAPTURE_PORT', '8014')),
            'capture_folder': os.environ.get('DATACAPTURE_FOLDER', 'captures'),
            'simulate_camera': str(os.environ.get('SIMULATE_CAMERA', 'false')).lower() in ('1', 'true', 'yes', 'on'),
            'camera_source': os.environ.get('CAMERA_SOURCE', 'auto'),
            'ros_color_topic': os.environ.get('ROS_COLOR_TOPIC', '/camera/camera/color/image_raw'),
            'ros_depth_aligned_topic': os.environ.get('ROS_DEPTH_ALIGNED_TOPIC', '/camera/camera/aligned_depth_to_color/image_raw'),
            'ros_depth_raw_topic': os.environ.get('ROS_DEPTH_RAW_TOPIC', '/camera/camera/depth/image_rect_raw'),
        }
        if not self._started or self.node is None:
            return defaults

        try:
            host_val = str(self.node.get_parameter('host').value)
            port_raw = self.node.get_parameter('port').value
            folder_val = str(self.node.get_parameter('capture_folder').value)
            sim_raw = self.node.get_parameter('simulate_camera').value
            sim_val = (
                sim_raw if isinstance(sim_raw, bool)
                else str(sim_raw).strip().lower() in ('1', 'true', 'yes', 'on')
            )
            return {
                'host': host_val or defaults['host'],
                'port': int(port_raw),
                'capture_folder': folder_val or defaults['capture_folder'],
                'simulate_camera': sim_val,
                'camera_source': str(self.node.get_parameter('camera_source').value) or defaults['camera_source'],
                'ros_color_topic': str(self.node.get_parameter('ros_color_topic').value) or defaults['ros_color_topic'],
                'ros_depth_aligned_topic': str(self.node.get_parameter('ros_depth_aligned_topic').value) or defaults['ros_depth_aligned_topic'],
                'ros_depth_raw_topic': str(self.node.get_parameter('ros_depth_raw_topic').value) or defaults['ros_depth_raw_topic'],
            }
        except Exception:
            return defaults

    def _publish_status(self):
        if not self._started or self.status_pub is None or self.recorder_ref is None:
            return
        try:
            payload = {
                'is_recording': bool(self.recorder_ref.is_recording),
                'recording_mode': self.recorder_ref.recording_mode,
                'imu_available': bool(self.recorder_ref.imu_available),
                'selected_topics': list(getattr(self.recorder_ref, 'selected_ros_topics', [])),
                'recorded_frames': int(getattr(self.recorder_ref, 'recorded_frames_count', 0)),
                'domain_id': self.domain_id,
                'ip': self._local_ip,
            }
            msg = String()
            msg.data = json.dumps(payload, ensure_ascii=False)
            self.status_pub.publish(msg)
        except Exception:
            pass

    def _handle_start_service(self, request, response):
        if self.recorder_ref is None:
            response.success = False
            response.message = 'Recorder is not initialized.'
            return response
        if self.recorder_ref.is_recording:
            response.success = False
            response.message = 'Recording is already in progress.'
            return response
        if getattr(self.recorder_ref, 'is_finalizing', False):
            response.success = False
            response.message = 'Previous recording is still finalizing.'
            return response
        try:
            self.recorder_ref.start_recording()
            response.success = True
            response.message = f'Recording started ({self.recorder_ref.recording_mode}).'
        except Exception as e:
            response.success = False
            response.message = f'Failed to start recording: {e}'
        return response

    def _handle_stop_service(self, request, response):
        if self.recorder_ref is None:
            response.success = False
            response.message = 'Recorder is not initialized.'
            return response
        if not self.recorder_ref.is_recording:
            response.success = False
            response.message = 'No active recording.'
            return response
        try:
            zips = self.recorder_ref.stop_recording()
            response.success = True
            response.message = f'Recording finished: {", ".join(zips)}'
        except Exception as e:
            response.success = False
            response.message = f'Failed to stop recording: {e}'
        return response

    def list_topics(self, hide_internal: bool = True) -> list:
        """
        Discover all active topics in this ROS 2 node and remote nodes on the same network,
        including publisher node names and resolved origin IPv4 addresses.
        """
        if not self._started or self.node is None:
            return []

        topics_info = []
        try:
            names_and_types = self.node.get_topic_names_and_types()
        except Exception:
            return []

        for name, types in sorted(names_and_types, key=lambda item: item[0]):
            if hide_internal and name in self.INTERNAL_TOPICS:
                continue
            primary_type = types[0] if types else ''
            supported = False
            if primary_type and get_message is not None:
                try:
                    get_message(primary_type)
                    supported = True
                except Exception:
                    supported = False

            publisher_ips_set = set()
            publisher_nodes_set = set()
            pub_count = 0
            try:
                pubs = self.node.get_publishers_info_by_topic(name)
                pub_count = len(pubs)
                for p in pubs:
                    ns = (p.node_namespace or '/').rstrip('/')
                    full_node = f"{ns}/{p.node_name}" if ns else f"/{p.node_name}"
                    publisher_nodes_set.add(full_node)
                    ip = self._resolve_publisher_ip(p.endpoint_gid)
                    if ip:
                        publisher_ips_set.add(ip)
            except Exception:
                pass

            publisher_ips = sorted(publisher_ips_set)
            publisher_nodes = sorted(publisher_nodes_set)
            if publisher_ips:
                origin_ip = ', '.join(publisher_ips)
            elif pub_count == 0:
                origin_ip = 'no publisher'
            else:
                origin_ip = 'resolving IP...'

            topics_info.append({
                'name': name,
                'types': list(types),
                'primary_type': primary_type,
                'supported': supported,
                'publishers': pub_count,
                'publisher_ips': publisher_ips,
                'publisher_nodes': publisher_nodes,
                'origin_ip': origin_ip,
            })

        return topics_info

    def has_topic(self, topic_name: str) -> bool:
        """Check whether a specific topic is currently advertised in the ROS 2 graph."""
        if not self._started or self.node is None or not topic_name:
            return False
        try:
            return any(name == topic_name for name, _ in self.node.get_topic_names_and_types())
        except Exception:
            return False

    def subscribe_camera_topics(
        self,
        color_topic: str,
        depth_aligned_topic: str,
        depth_raw_topic: str,
        on_color_cb,
        on_depth_aligned_cb,
        on_depth_raw_cb,
    ) -> bool:
        """Subscribe to sensor_msgs/msg/Image topics published by an external RealSense ROS 2 node."""
        if not self._started or self.node is None or Image is None:
            return False

        with self._camera_lock:
            if self._camera_subs:
                # Already subscribed: avoid destroying/recreating across threads
                return True

            targets = [
                (color_topic, on_color_cb),
                (depth_aligned_topic, on_depth_aligned_cb),
                (depth_raw_topic, on_depth_raw_cb),
            ]
            for topic_name, cb in targets:
                if not topic_name or cb is None:
                    continue
                qos = self._build_compatible_qos(topic_name)
                qos.depth = 5
                sub = self.node.create_subscription(Image, topic_name, cb, qos)
                self._camera_subs.append(sub)
            return len(self._camera_subs) > 0

    def unsubscribe_camera_topics(self):
        """Destroy ROS 2 camera topic subscriptions."""
        with self._camera_lock:
            for sub in self._camera_subs:
                try:
                    if self.node is not None:
                        self.node.destroy_subscription(sub)
                except Exception:
                    pass
            self._camera_subs = []

    def _build_compatible_qos(self, topic_name: str):
        """Build a QoSProfile compatible with active publishers on the topic."""
        reliability = ReliabilityPolicy.BEST_EFFORT
        durability = DurabilityPolicy.VOLATILE
        try:
            pubs = self.node.get_publishers_info_by_topic(topic_name)
            if pubs:
                all_reliable = all(
                    p.qos_profile.reliability == ReliabilityPolicy.RELIABLE for p in pubs
                )
                if all_reliable:
                    reliability = ReliabilityPolicy.RELIABLE

                all_transient = all(
                    p.qos_profile.durability == DurabilityPolicy.TRANSIENT_LOCAL for p in pubs
                )
                if all_transient:
                    durability = DurabilityPolicy.TRANSIENT_LOCAL
        except Exception:
            pass

        return QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=20,
            reliability=reliability,
            durability=durability,
        )

    # --- Live topic inspection before adding to recording ---
    def start_topic_preview(self, topic_name: str, msg_type: str = ''):
        """
        Create a temporary subscription for live inspection of topic payloads.
        Returns (preview_id, None) on success or (None, error_message).
        """
        if not self._started or self.node is None:
            return None, 'ROS 2 node is not active.'

        if not msg_type:
            for t in self.list_topics(hide_internal=False):
                if t['name'] == topic_name:
                    msg_type = t['primary_type']
                    break

        if not msg_type:
            return None, 'Message type could not be identified for this topic.'

        try:
            msg_cls = get_message(msg_type)
        except Exception as e:
            return None, f"Message type '{msg_type}' is not available in this container ({e})."

        preview_id = uuid.uuid4().hex[:8]
        qos = self._build_compatible_qos(topic_name)

        with self._lock:
            self._previews[preview_id] = {
                'topic': topic_name,
                'type': msg_type,
                'sub': None,
                'count': 0,
                'start_ts': time.time(),
                'last_ts': 0.0,
                'last_convert_ts': 0.0,
                'last_iso': '',
                'last_data': None,
            }

        sub = self.node.create_subscription(
            msg_cls,
            topic_name,
            lambda msg, pid=preview_id: self._on_preview_message(pid, msg),
            qos,
        )

        with self._lock:
            if preview_id in self._previews:
                self._previews[preview_id]['sub'] = sub
            else:
                try:
                    self.node.destroy_subscription(sub)
                except Exception:
                    pass

        return preview_id, None

    def _on_preview_message(self, preview_id: str, msg):
        now_ts = time.time()
        should_convert = False
        with self._lock:
            entry = self._previews.get(preview_id)
            if entry is None:
                return
            entry['count'] += 1
            entry['last_ts'] = now_ts
            entry['last_iso'] = datetime.fromtimestamp(now_ts).strftime('%H:%M:%S.%f')[:-3]
            if entry['last_data'] is None or (now_ts - entry['last_convert_ts']) >= 0.15:
                entry['last_convert_ts'] = now_ts
                should_convert = True

        if should_convert:
            converted = ros_msg_to_dict(msg)
            with self._lock:
                entry = self._previews.get(preview_id)
                if entry is not None:
                    entry['last_data'] = converted

    def get_topic_preview(self, preview_id: str):
        """Return a snapshot of messages received by a temporary preview subscription."""
        with self._lock:
            entry = self._previews.get(preview_id)
            if entry is None:
                return None
            elapsed = max(0.001, time.time() - entry['start_ts'])
            hz = round(entry['count'] / elapsed, 1)
            data_copy = dict(entry['last_data']) if isinstance(entry['last_data'], dict) else entry['last_data']
            return {
                'topic': entry['topic'],
                'type': entry['type'],
                'count': entry['count'],
                'hz': hz,
                'last_iso': entry['last_iso'],
                'last_data': data_copy,
            }

    def stop_topic_preview(self, preview_id: str):
        """Close and destroy a temporary live preview subscription."""
        if not preview_id:
            return
        with self._lock:
            entry = self._previews.pop(preview_id, None)
        if entry is not None and entry.get('sub') is not None and self.node is not None:
            try:
                self.node.destroy_subscription(entry['sub'])
            except Exception:
                pass

    # --- Synchronized topic recording ---
    def start_topic_recording(
        self,
        topics: list,
        capture_folder: str,
        mode_tag: str,
        timestamp: str,
        start_time: float,
    ) -> list:
        """
        Open per-topic CSV logs and the frame-by-frame sync table (ROS2_sync_frames_*.csv),
        creating dynamic subscriptions strictly for the duration of the recording.
        """
        if not self._started or self.node is None or not topics:
            return []

        available_map = {t['name']: t for t in self.list_topics(hide_internal=False)}

        with self._lock:
            self._cleanup_recording_handles_locked()
            self._recording_active = True
            self._current_frame_index = 0
            self._recording_start_time = start_time
            self._created_filenames = []
            self._active_topics_order = []

            for topic in topics:
                info = available_map.get(topic)
                if not info or not info.get('primary_type'):
                    print(f"[WARN] ROS 2 topic '{topic}' not found when starting recording; skipped.")
                    continue
                msg_type = info['primary_type']
                try:
                    msg_cls = get_message(msg_type)
                    sample_dict = ros_msg_to_dict(msg_cls())
                    flat_keys = list(flatten_dict(sample_dict).keys())
                except Exception as e:
                    print(f"[WARN] Message type '{msg_type}' for '{topic}' unavailable in container ({e}); skipped.")
                    continue

                sanitized = sanitize_topic_name(topic)
                csv_filename = f"ROS2_topic_{sanitized}_{mode_tag}_{timestamp}.csv"
                csv_filepath = os.path.join(capture_folder, csv_filename)
                fobj = open(csv_filepath, mode='w', newline='', encoding='utf-8')
                writer = csv.writer(fobj)
                writer.writerow(
                    ['frame_index', 'timestamp_iso', 'elapsed_sec', 'ros_time_ns', 'msg_stamp_ns']
                    + flat_keys
                    + ['raw_json']
                )

                self._topic_files[topic] = fobj
                self._topic_writers[topic] = writer
                self._topic_flat_keys[topic] = flat_keys
                self._topic_types[topic] = msg_type
                self._topic_msg_counts[topic] = 0
                self._created_filenames.append(csv_filename)
                self._active_topics_order.append(topic)

                qos = self._build_compatible_qos(topic)
                sub = self.node.create_subscription(
                    msg_cls,
                    topic,
                    lambda msg, t=topic: self._on_topic_message(t, msg),
                    qos,
                )
                self._subscriptions[topic] = sub

            if self._active_topics_order:
                sync_filename = f"ROS2_sync_frames_{mode_tag}_{timestamp}.csv"
                sync_filepath = os.path.join(capture_folder, sync_filename)
                self._sync_file = open(sync_filepath, mode='w', newline='', encoding='utf-8')
                self._sync_writer = csv.writer(self._sync_file)
                header = ['frame_index', 'timestamp_iso', 'elapsed_sec', 'realsense_hw_ts_ms', 'ros_time_ns']
                for topic in self._active_topics_order:
                    s = sanitize_topic_name(topic)
                    header.extend([f'{s}__age_ms', f'{s}__json'])
                self._sync_writer.writerow(header)
                self._created_filenames.append(sync_filename)
            else:
                self._recording_active = False

            return list(self._created_filenames)

    def _on_topic_message(self, topic: str, msg):
        now_ts = time.time()
        try:
            ros_ns = int(self.node.get_clock().now().nanoseconds) if self.node else int(now_ts * 1e9)
        except Exception:
            ros_ns = int(now_ts * 1e9)

        msg_dict = ros_msg_to_dict(msg)
        msg_stamp_ns = extract_msg_header_stamp_ns(msg_dict)
        flat = flatten_dict(msg_dict)
        raw_json = json.dumps(msg_dict, ensure_ascii=False, separators=(',', ':'))

        with self._lock:
            if not self._recording_active or topic not in self._topic_writers:
                return

            self._latest_by_topic[topic] = {
                'recv_ts': now_ts,
                'ros_ns': ros_ns,
                'raw_json': raw_json,
            }
            elapsed_s = round(now_ts - self._recording_start_time, 4)
            iso_time = datetime.fromtimestamp(now_ts).strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
            flat_keys = self._topic_flat_keys.get(topic, [])
            row = [
                self._current_frame_index,
                iso_time,
                elapsed_s,
                ros_ns,
                msg_stamp_ns if msg_stamp_ns is not None else '',
            ]
            for k in flat_keys:
                row.append(flat.get(k, ''))
            row.append(raw_json)
            self._topic_writers[topic].writerow(row)
            self._topic_msg_counts[topic] = self._topic_msg_counts.get(topic, 0) + 1

    def record_frame_sync(self, frame_index: int, now_ts: float, elapsed_s: float, hw_timestamp_ms: float):
        """Record the latest synchronized snapshot of each selected topic for the current video frame."""
        with self._lock:
            self._current_frame_index = frame_index
            if not self._recording_active or self._sync_writer is None:
                return
            try:
                ros_ns = int(self.node.get_clock().now().nanoseconds) if self.node else int(now_ts * 1e9)
            except Exception:
                ros_ns = int(now_ts * 1e9)

            iso_time = datetime.fromtimestamp(now_ts).strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
            row = [frame_index, iso_time, elapsed_s, round(hw_timestamp_ms, 2), ros_ns]

            for topic in self._active_topics_order:
                latest = self._latest_by_topic.get(topic)
                if latest is None:
                    row.extend(['', ''])
                else:
                    age_ms = round((now_ts - latest['recv_ts']) * 1000.0, 2)
                    row.extend([age_ms, latest['raw_json']])

            self._sync_writer.writerow(row)

    def _cleanup_recording_handles_locked(self):
        for sub in self._subscriptions.values():
            try:
                if self.node is not None:
                    self.node.destroy_subscription(sub)
            except Exception:
                pass
        self._subscriptions = {}

        for fobj in self._topic_files.values():
            try:
                fobj.flush()
                fobj.close()
            except Exception:
                pass
        self._topic_files = {}
        self._topic_writers = {}
        self._topic_flat_keys = {}

        if self._sync_file is not None:
            try:
                self._sync_file.flush()
                self._sync_file.close()
            except Exception:
                pass
        self._sync_file = None
        self._sync_writer = None
        self._latest_by_topic = {}

    def stop_topic_recording(self) -> dict:
        """Destroy dynamic subscriptions, close CSV files, and return the ROS 2 session summary."""
        with self._lock:
            self._recording_active = False
            summary = {
                'topics': {
                    t: {
                        'type': self._topic_types.get(t, ''),
                        'messages': self._topic_msg_counts.get(t, 0),
                    }
                    for t in self._active_topics_order
                },
                'files': list(self._created_filenames),
            }
            self._cleanup_recording_handles_locked()
            self._topic_types = {}
            self._topic_msg_counts = {}
            self._active_topics_order = []
            self._created_filenames = []
            return summary

    def stop(self):
        """Safely shut down subscriptions, previews, SPDP listener, executor, ROS 2 node, and rclpy."""
        try:
            self.stop_topic_recording()
        except Exception:
            pass

        try:
            self.unsubscribe_camera_topics()
        except Exception:
            pass

        with self._lock:
            preview_ids = list(self._previews.keys())
        for pid in preview_ids:
            self.stop_topic_preview(pid)

        self._spdp_stop.set()
        if self._spdp_sock is not None:
            try:
                self._spdp_sock.close()
            except Exception:
                pass
            self._spdp_sock = None

        self._started = False
        if self.executor is not None:
            try:
                self.executor.shutdown()
            except Exception:
                pass
        if self.node is not None:
            try:
                self.node.destroy_node()
            except Exception:
                pass
            self.node = None
        if self._owns_rclpy and rclpy is not None:
            try:
                if rclpy.ok():
                    rclpy.shutdown()
            except Exception:
                pass
            self._owns_rclpy = False
