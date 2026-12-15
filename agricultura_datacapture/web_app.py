import os
import json
import time
import zipfile
from fastapi.responses import StreamingResponse
from nicegui import app, ui


def configure_web_app(recorder, ros2_bridge, capture_folder: str = 'captures'):
    """Configure HTTP/MJPEG endpoints and the NiceGUI interface for VideoRecorder and ROS2TopicBridge."""
    capture_dir = os.path.abspath(capture_folder)
    os.makedirs(capture_dir, exist_ok=True)
    app.add_static_files('/captures', capture_dir)

    def generate_mjpeg():
        """
        Native HTTP MJPEG streaming endpoint strictly capped at 2 FPS (500 ms per frame).
        Prevents saturation and congestion on field Wi-Fi/hotspot links.
        """
        recorder.start_camera()
        while True:
            frame_bytes = recorder.get_frame()
            if frame_bytes:
                yield (
                    b'--frame\r\n'
                    b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n'
                )
            time.sleep(0.50)

    @app.get('/video_feed')
    def video_feed_endpoint():
        return StreamingResponse(
            generate_mjpeg(),
            media_type='multipart/x-mixed-replace; boundary=frame'
        )

    @ui.page('/')
    def index():
        ui.query('body').classes('bg-slate-100 font-sans')

        last_known_zips = []
        last_ui_recording_state = None
        last_ui_mode_state = None
        last_ui_imu_record_state = None
        last_ui_topics_state = None
        last_topics_render_key = None
        discovered_topics_cache = []
        topic_filter_text = ''
        hide_internal_topics = True

        # --- HEADER ---
        with ui.header().classes('bg-slate-800 text-white px-6 py-4 shadow-md flex justify-between items-center'):
            with ui.row().classes('items-center gap-3'):
                ui.icon('videocam', size='md').classes('text-blue-400')
                ui.label('ROS 2 Jazzy Dashboard • RealSense D435 + IMU').classes('text-xl font-bold tracking-wide')
            with ui.row().classes('items-center gap-2'):
                if ros2_bridge is not None and ros2_bridge.available:
                    ui.badge(
                        f'ROS 2 Jazzy • Domain {ros2_bridge.domain_id}',
                        color='green-6'
                    ).classes('px-3 py-1 text-xs')
                else:
                    ui.badge('ROS 2 Offline', color='grey-6').classes('px-3 py-1 text-xs')
                ui.label('ZIP Dataset Gallery').classes('text-xs bg-slate-700 px-3 py-1 rounded-full text-slate-300')

        with ui.element('div').classes('max-w-6xl mx-auto p-6 w-full'):
            with ui.grid().classes('grid-cols-1 lg:grid-cols-2 gap-6 w-full'):

                # --- CAMERA STREAM & RECORDING CONTROLS CARD ---
                with ui.card().classes('w-full p-5 shadow-sm rounded-xl border border-slate-200 bg-white flex flex-col justify-between'):
                    with ui.row().classes('justify-between items-center w-full mb-3'):
                        ui.label('Live Preview (2 FPS Low-Bandwidth)').classes('text-lg font-semibold text-slate-800')

                        with ui.row().classes('items-center gap-2'):
                            ui.select(
                                options=recorder.available_sensors,
                                value=recorder.active_stream_sensor,
                                on_change=lambda e: setattr(recorder, 'active_stream_sensor', e.value)
                            ).props('dense options-dense outlined').classes('w-52 text-xs')

                            status_badge = ui.badge('Idle', color='grey-6').classes('px-3 py-1 text-xs')

                    # Native 2 FPS MJPEG preview container
                    with ui.element('div').classes('w-full aspect-video bg-slate-900 rounded-lg overflow-hidden flex items-center justify-center shadow-inner'):
                        ui.html(
                            '<img src="/video_feed" style="width: 100%; height: 100%; object-fit: contain;" />'
                        ).classes('w-full h-full')

                    # --- RECORDING, MPU-9250 IMU & ROS 2 TOPICS PANEL ---
                    with ui.column().classes('w-full mt-4 gap-3'):
                        ui.separator().classes('my-1')

                        # Row 1: Video recording mode selector
                        with ui.row().classes('w-full items-center justify-between gap-4'):
                            ui.label('Recording Mode (30 FPS):').classes('text-xs font-medium text-slate-600')

                            select_modo_gravacao = ui.select(
                                options=recorder.recording_modes,
                                value=recorder.recording_mode,
                                on_change=lambda e: setattr(recorder, 'recording_mode', e.value)
                            ).props('dense options-dense outlined').classes('flex-grow max-w-xs text-xs')

                        # Row 2: MPU-9250 IMU status on I2C bus
                        with ui.row().classes('w-full items-center justify-between bg-slate-50 px-3 py-2 rounded-lg border border-slate-200'):
                            with ui.row().classes('items-center gap-2'):
                                ui.icon('sensors', size='sm').classes('text-slate-600')
                                ui.label('I2C Sensor (MPU-9250):').classes('text-xs font-medium text-slate-700')
                                if recorder.imu_available:
                                    ui.badge('IMU Active', color='green-6').classes('px-2 py-0.5 text-[11px]')
                                else:
                                    ui.badge('IMU Offline', color='grey-5').classes('px-2 py-0.5 text-[11px]')

                            if recorder.imu_available:
                                chk_imu = ui.checkbox(
                                    'Record synchronized IMU (.csv)',
                                    value=recorder.record_imu,
                                    on_change=lambda e: setattr(recorder, 'record_imu', e.value)
                                ).props('dense size=sm color=primary').classes('text-xs text-slate-700 font-medium')
                            else:
                                chk_imu = None
                                ui.label('Not detected on I2C bus').classes('text-[11px] text-slate-400 italic')

                        # Row 3: Topic discovery with source IP, live inspection modal, and topic selection
                        with ui.column().classes('w-full bg-blue-50/60 px-3 py-2.5 rounded-lg border border-blue-200 gap-2'):
                            with ui.row().classes('w-full items-center justify-between'):
                                with ui.row().classes('items-center gap-2'):
                                    ui.icon('hub', size='sm').classes('text-blue-700')
                                    ui.label('ROS 2 Topics (Frame-Synchronized):').classes('text-xs font-semibold text-slate-700')
                                    topics_count_badge = ui.badge('0 topic(s) on network', color='blue-6').props('outline dense').classes('text-[10px]')

                                with ui.row().classes('items-center gap-2'):
                                    def on_toggle_internal(e):
                                        nonlocal hide_internal_topics
                                        hide_internal_topics = bool(e.value)
                                        atualizar_topicos_ros2(force=True)

                                    chk_hide_internal = ui.checkbox(
                                        'Hide internal',
                                        value=True,
                                        on_change=on_toggle_internal
                                    ).props('dense size=xs').classes('text-[11px] text-slate-600')

                                    btn_refresh_topics = ui.button(
                                        icon='refresh',
                                        on_click=lambda: atualizar_topicos_ros2(force=True)
                                    ).props('flat round dense size=xs color=blue-7').tooltip('Refresh network topics and IPs')

                            # Chips of topics selected for recording
                            selected_topics_container = ui.row().classes('w-full flex-wrap gap-1.5 items-center')

                            # Quick filter input by topic name, type, or IP
                            def on_filter_change(e):
                                nonlocal topic_filter_text
                                topic_filter_text = (e.value or '').strip().lower()
                                render_topics_list(force=True)

                            input_topic_filter = ui.input(
                                placeholder='Filter by topic, type, or IP... (click a topic to inspect live data)',
                                on_change=on_filter_change,
                            ).props('dense outlined clearable').classes('w-full text-xs bg-white')

                            # Scrollable list of discovered topics with origin IP badges
                            topics_list_container = ui.column().classes(
                                'w-full max-h-48 overflow-y-auto gap-1 bg-white p-1.5 rounded border border-blue-100'
                            )

                            if ros2_bridge is None or not ros2_bridge.available:
                                input_topic_filter.disable()
                                btn_refresh_topics.disable()
                                chk_hide_internal.disable()

                        # Row 4: Start / Stop Recording button
                        with ui.row().classes('w-full justify-end mt-1'):
                            def toggle_gravar():
                                """Toggle synchronized hardware + ROS 2 topic recording."""
                                if getattr(recorder, 'is_finalizing', False):
                                    ui.notify('Please wait while the previous archive is finalizing...', color='info', icon='hourglass_top')
                                    return

                                if not recorder.is_recording:
                                    recorder.start_recording()
                                    modo_desc = recorder.recording_modes.get(recorder.recording_mode, '')
                                    extras = []
                                    if recorder.imu_available and recorder.record_imu:
                                        extras.append('IMU 9250')
                                    if recorder.selected_ros_topics:
                                        extras.append(f'{len(recorder.selected_ros_topics)} ROS 2 topic(s)')
                                    extra_str = f" + {' + '.join(extras)}" if extras else ''
                                    ui.notify(f'Recording started: {modo_desc}{extra_str}', color='warning', icon='fiber_manual_record')
                                else:
                                    zip_list = recorder.stop_recording()
                                    if zip_list:
                                        ui.notify(f'Recording archived successfully: {zip_list[0]}', color='positive', icon='folder_zip')
                                    else:
                                        ui.notify('No frames were captured!', color='negative', icon='warning')
                                    checar_e_atualizar_galeria(force=True)

                                sincronizar_status_ui()

                            btn_gravar = ui.button('Start Recording', icon='videocam', on_click=toggle_gravar)\
                                .props('unelevated color=primary').classes('rounded-lg')

                # --- ZIP DATASET GALLERY CARD ---
                with ui.card().classes('w-full p-5 shadow-sm rounded-xl border border-slate-200 bg-white flex flex-col'):
                    with ui.row().classes('justify-between items-center w-full mb-3'):
                        with ui.row().classes('items-center gap-2'):
                            ui.label('ZIP Dataset Gallery').classes('text-lg font-semibold text-slate-800')
                            ui.badge('Datasets (.ZIP)', color='amber-8').props('outline dense').classes('text-[10px]')

                        with ui.row().classes('gap-1'):
                            def limpar_tudo():
                                """Remove all ZIP packages and thumbnails from the captures folder."""
                                if os.path.exists(capture_dir):
                                    for f in os.listdir(capture_dir):
                                        if f.endswith(('.zip', '_thumb.jpg', '.mp4', '.csv', '.json')):
                                            try:
                                                os.remove(os.path.join(capture_dir, f))
                                            except Exception:
                                                pass
                                    ui.notify('All recordings were deleted!', color='warning', icon='delete')
                                    checar_e_atualizar_galeria(force=True)

                            ui.button(icon='delete_sweep', on_click=limpar_tudo).props('flat round size=sm color=red').tooltip('Delete All')
                            ui.button(icon='refresh', on_click=lambda: checar_e_atualizar_galeria(force=True)).props('flat round size=sm').tooltip('Refresh Manually')

                    gallery_container = ui.element('div').classes('w-full flex-grow h-80 overflow-y-auto p-2 border border-slate-100 rounded-lg bg-slate-50')

        # --- ROS 2 Topic Helpers & Live Inspection Modal ---
        def remover_topico_selecionado(topic_name: str):
            if recorder.is_recording or getattr(recorder, 'is_finalizing', False):
                ui.notify('Stop recording before modifying topics.', color='warning', icon='lock')
                return
            if topic_name in recorder.selected_ros_topics:
                recorder.selected_ros_topics = [t for t in recorder.selected_ros_topics if t != topic_name]
                ui.notify(f'Topic removed: {topic_name}', color='info', icon='remove_circle')
                render_selected_topics()
                render_topics_list(force=True)

        def adicionar_topico_selecionado(topic_name: str):
            if recorder.is_recording or getattr(recorder, 'is_finalizing', False):
                ui.notify('Stop recording before modifying topics.', color='warning', icon='lock')
                return
            if topic_name not in recorder.selected_ros_topics:
                recorder.selected_ros_topics = list(recorder.selected_ros_topics) + [topic_name]
                ui.notify(f'Topic added to recording: {topic_name}', color='positive', icon='check_circle')
                render_selected_topics()
                render_topics_list(force=True)

        def render_selected_topics():
            """Display chips for topics selected to be recorded alongside video."""
            ip_map = {t['name']: t.get('origin_ip', '') for t in discovered_topics_cache}
            selected_topics_container.clear()
            with selected_topics_container:
                if not recorder.selected_ros_topics:
                    ui.label('No topics selected. Click a topic below to inspect live data and add it.').classes(
                        'text-[11px] text-slate-500 italic'
                    )
                else:
                    ui.label('Selected:').classes('text-[11px] font-semibold text-slate-600')
                    for tname in recorder.selected_ros_topics:
                        ip_str = ip_map.get(tname, '')
                        chip_label = f"{tname} • {ip_str}" if ip_str and ip_str != 'no publisher' else tname
                        info_obj = next(
                            (x for x in discovered_topics_cache if x['name'] == tname),
                            {'name': tname, 'primary_type': '', 'supported': True, 'origin_ip': ip_str or 'resolving IP...', 'publisher_nodes': []},
                        )
                        with ui.row().classes('items-center gap-1 bg-emerald-100 text-emerald-900 border border-emerald-300 rounded-full px-2 py-0.5 text-[11px]'):
                            ui.label(chip_label).classes('font-mono cursor-pointer').on(
                                'click', lambda _e, info=info_obj: abrir_modal_topico(info)
                            ).tooltip('Click to inspect live data')
                            if not recorder.is_recording:
                                ui.icon('close', size='14px').classes('cursor-pointer text-emerald-800 hover:text-red-600').on(
                                    'click', lambda _e, t=tname: remover_topico_selecionado(t)
                                ).tooltip('Remove topic')

        def abrir_modal_topico(topic_info: dict):
            """
            Open live inspection modal displaying incoming messages for the selected topic,
            with publisher IP/node metadata and an Add/Remove recording button.
            """
            if ros2_bridge is None or not ros2_bridge.available:
                ui.notify('ROS 2 is offline in this environment.', color='warning', icon='warning')
                return

            tname = topic_info['name']
            ptype = topic_info.get('primary_type', '')
            origin_ip = topic_info.get('origin_ip', 'resolving IP...')
            pub_nodes = ', '.join(topic_info.get('publisher_nodes') or []) or 'none detected'

            preview_id, err_msg = ros2_bridge.start_topic_preview(tname, ptype)
            cleaned_up = False
            preview_timer = None

            def cleanup_preview():
                nonlocal cleaned_up, preview_timer
                if cleaned_up:
                    return
                cleaned_up = True
                if preview_timer is not None:
                    try:
                        preview_timer.cancel()
                    except Exception:
                        pass
                    preview_timer = None
                if preview_id:
                    ros2_bridge.stop_topic_preview(preview_id)

            with ui.dialog() as dialog, ui.card().classes('w-full max-w-2xl'):
                def close_dialog():
                    cleanup_preview()
                    dialog.close()

                dialog.on('hide', lambda _e: cleanup_preview())

                with ui.row().classes('w-full items-center justify-between'):
                    with ui.column().classes('gap-0.5'):
                        ui.label(tname).classes('text-base font-bold font-mono text-slate-800 break-all')
                        with ui.row().classes('items-center gap-2 flex-wrap'):
                            ui.badge(ptype or 'unknown type', color='slate-7').props('outline dense').classes('text-[10px]')
                            ui.badge(f'IP: {origin_ip}', color='indigo-6').props('dense').classes('text-[10px]')
                    ui.button(icon='close', on_click=close_dialog).props('flat round dense size=sm text-slate-500')

                ui.label(f'Publisher node(s): {pub_nodes}').classes('text-[11px] text-slate-500 break-all')
                ui.separator().classes('my-1')

                status_line = ui.label(
                    'Waiting for live messages...' if not err_msg else f'Unavailable: {err_msg}'
                ).classes('text-xs font-medium text-blue-700')

                json_box = ui.label(
                    'No messages received on this topic yet.' if not err_msg else err_msg
                ).classes(
                    'w-full max-h-72 overflow-y-auto bg-slate-900 text-emerald-300 font-mono text-xs p-3 rounded-lg whitespace-pre-wrap break-all'
                )

                def refresh_preview():
                    if cleaned_up or not preview_id:
                        return
                    snap = ros2_bridge.get_topic_preview(preview_id)
                    if snap is None:
                        return
                    if snap['count'] == 0:
                        status_line.set_text('Connected to topic • Waiting for first message...')
                    else:
                        status_line.set_text(
                            f"Received: {snap['count']} msg(s) • Rate: {snap['hz']} Hz • Last: {snap['last_iso']}"
                        )
                        if snap['last_data'] is not None:
                            json_box.set_text(json.dumps(snap['last_data'], indent=2, ensure_ascii=False))

                if preview_id:
                    preview_timer = ui.timer(0.4, refresh_preview)

                already_added = tname in recorder.selected_ros_topics
                is_locked = bool(recorder.is_recording or getattr(recorder, 'is_finalizing', False))

                with ui.row().classes('w-full justify-end gap-2 mt-3'):
                    ui.button('Close', on_click=close_dialog).props('outline color=grey-7')

                    if already_added:
                        def on_remove_click():
                            remover_topico_selecionado(tname)
                            close_dialog()

                        btn_action = ui.button('Remove from Recording', icon='remove_circle', on_click=on_remove_click)\
                            .props('unelevated color=negative')
                        if is_locked:
                            btn_action.disable()
                    else:
                        def on_add_click():
                            adicionar_topico_selecionado(tname)
                            close_dialog()

                        btn_action = ui.button('Add to Recording', icon='add_circle', on_click=on_add_click)\
                            .props('unelevated color=positive')
                        if is_locked or err_msg is not None or not topic_info.get('supported', True):
                            btn_action.disable()

            dialog.open()

        def render_topics_list(force=False):
            """Render the discovered topics list with origin IP badges and live inspection click handlers."""
            nonlocal last_topics_render_key

            if ros2_bridge is None or not ros2_bridge.available:
                if force or last_topics_render_key != 'offline':
                    last_topics_render_key = 'offline'
                    topics_list_container.clear()
                    with topics_list_container:
                        ui.label('ROS 2 offline in this environment.').classes('text-[11px] text-slate-400 italic p-2')
                return

            filtered = []
            for item in discovered_topics_cache:
                haystack = f"{item['name']} {item.get('primary_type', '')} {item.get('origin_ip', '')}".lower()
                if topic_filter_text and topic_filter_text not in haystack:
                    continue
                filtered.append(item)

            render_key = (
                tuple((x['name'], x.get('primary_type'), x.get('origin_ip'), x.get('supported')) for x in filtered),
                tuple(recorder.selected_ros_topics),
                bool(recorder.is_recording),
            )
            if not force and render_key == last_topics_render_key:
                return
            last_topics_render_key = render_key

            topics_list_container.clear()
            with topics_list_container:
                if not filtered:
                    ui.label('No topics match the current filter.').classes('text-[11px] text-slate-400 italic p-2')
                else:
                    for item in filtered:
                        tname = item['name']
                        ptype = item.get('primary_type') or 'unknown'
                        origin_ip = item.get('origin_ip', 'resolving IP...')
                        pub_nodes = ', '.join(item.get('publisher_nodes') or []) or 'no publisher node'
                        is_selected = tname in recorder.selected_ros_topics
                        supported = item.get('supported', False)

                        row_bg = 'bg-emerald-50 border-emerald-200 hover:bg-emerald-100' if is_selected else 'bg-slate-50 border-slate-200 hover:bg-blue-50'
                        with ui.row().classes(
                            f'w-full items-center justify-between px-2.5 py-1.5 rounded border cursor-pointer transition-colors {row_bg}'
                        ).on('click', lambda _e, info=item: abrir_modal_topico(info)):
                            with ui.column().classes('gap-0 min-w-0 flex-1'):
                                with ui.row().classes('items-center gap-1.5 flex-wrap'):
                                    ui.label(tname).classes('text-xs font-mono font-semibold text-slate-800 break-all')
                                    if not supported:
                                        ui.badge('missing type', color='orange-7').props('dense').classes('text-[9px] px-1')
                                ui.label(ptype).classes('text-[10px] text-slate-500 truncate')

                            with ui.row().classes('items-center gap-1.5 shrink-0'):
                                ip_badge_color = 'indigo-6' if item.get('publisher_ips') else 'grey-6'
                                ui.badge(f'IP: {origin_ip}', color=ip_badge_color).props('outline dense')\
                                    .classes('text-[10px] font-mono px-1.5').tooltip(f'Publisher(s): {pub_nodes}')

                                if is_selected:
                                    ui.badge('Added', color='green-6').props('dense').classes('text-[10px] px-1.5')
                                else:
                                    ui.icon('visibility', size='16px').classes('text-blue-600').tooltip('Click to inspect live data and add')

        def atualizar_topicos_ros2(force=False):
            """Query active topics on the ROS 2 network along with origin IPs and refresh the UI list."""
            nonlocal discovered_topics_cache
            if ros2_bridge is None or not ros2_bridge.available:
                render_selected_topics()
                render_topics_list(force=force)
                return

            discovered_topics_cache = ros2_bridge.list_topics(hide_internal=hide_internal_topics)
            topics_count_badge.set_text(f"{len(discovered_topics_cache)} topic(s) on network")
            render_selected_topics()
            render_topics_list(force=force)

        def sincronizar_status_ui():
            """Synchronize UI controls across multiple browsers without reloading the page."""
            nonlocal last_ui_recording_state, last_ui_mode_state, last_ui_imu_record_state, last_ui_topics_state
            atual = bool(recorder.is_recording)
            modo_atual = recorder.recording_mode
            imu_rec_atual = recorder.record_imu
            topics_atual = list(recorder.selected_ros_topics)

            if last_ui_mode_state != modo_atual:
                last_ui_mode_state = modo_atual
                select_modo_gravacao.value = modo_atual

            if chk_imu is not None and last_ui_imu_record_state != imu_rec_atual:
                last_ui_imu_record_state = imu_rec_atual
                chk_imu.value = imu_rec_atual

            if last_ui_topics_state != topics_atual:
                last_ui_topics_state = list(topics_atual)
                render_selected_topics()
                render_topics_list(force=True)

            if last_ui_recording_state != atual:
                last_ui_recording_state = atual
                if atual:
                    status_badge.set_text('Recording (30 FPS)')
                    status_badge.props('color=red-6')
                    btn_gravar.set_text('Stop Recording')
                    btn_gravar.props('color=negative icon=stop')
                    select_modo_gravacao.disable()
                    if chk_imu is not None:
                        chk_imu.disable()
                    if ros2_bridge is not None and ros2_bridge.available:
                        btn_refresh_topics.disable()
                        chk_hide_internal.disable()
                else:
                    status_badge.set_text('Idle')
                    status_badge.props('color=grey-6')
                    btn_gravar.set_text('Start Recording')
                    btn_gravar.props('color=primary icon=videocam')
                    select_modo_gravacao.enable()
                    if chk_imu is not None:
                        chk_imu.enable()
                    if ros2_bridge is not None and ros2_bridge.available:
                        btn_refresh_topics.enable()
                        chk_hide_internal.enable()
                render_selected_topics()
                render_topics_list(force=True)

        def deletar_zip(zip_filename):
            """Delete the ZIP archive and its associated thumbnail."""
            filepath = os.path.join(capture_dir, zip_filename)
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except Exception:
                    pass

                thumb_path = os.path.join(capture_dir, zip_filename.replace('.zip', '_thumb.jpg'))
                if os.path.exists(thumb_path):
                    try:
                        os.remove(thumb_path)
                    except Exception:
                        pass

                ui.notify(f'Archive deleted: {zip_filename}', color='info', icon='delete')
                checar_e_atualizar_galeria(force=True)

        def mostrar_propriedades_zip(zip_filename):
            """Open modal listing all files contained inside the .ZIP archive."""
            filepath = os.path.join(capture_dir, zip_filename)
            if not os.path.exists(filepath):
                return

            tamanho_mb = os.path.getsize(filepath) / (1024 * 1024)
            conteudo = []
            try:
                with zipfile.ZipFile(filepath, 'r') as zf:
                    for info in zf.infolist():
                        sz_mb = info.file_size / (1024 * 1024)
                        conteudo.append(f"• {info.filename} ({sz_mb:.2f} MB)")
            except Exception:
                conteudo = ["Failed to read ZIP contents"]

            with ui.dialog() as dialog, ui.card().classes('min-w-[340px]'):
                with ui.row().classes('w-full items-center justify-between mb-2'):
                    ui.label('ZIP Archive Contents').classes('text-lg font-bold text-slate-800')
                    ui.button(icon='close', on_click=dialog.close).props('flat round dense size=sm text-slate-500')

                ui.separator()
                with ui.column().classes('mt-4 gap-2 text-sm text-slate-600'):
                    ui.label(f'Archive: {zip_filename}').classes('break-all font-semibold')
                    ui.label(f'Total Size: {tamanho_mb:.2f} MB')
                    ui.label(f'Files in Archive ({len(conteudo)}):').classes('font-medium text-slate-700 mt-2')
                    for item in conteudo:
                        ui.label(item).classes('text-xs text-slate-600 ml-2 break-all')

                ui.button('Close', on_click=dialog.close).props('outline color=primary').classes('w-full mt-4')
            dialog.open()

        def _inspect_zip_summary(zip_path: str):
            try:
                with zipfile.ZipFile(zip_path, 'r') as zf:
                    names = zf.namelist()
                has_ros2 = any(n.startswith('ROS2_') for n in names)
                return len(names), has_ros2
            except Exception:
                return 0, False

        def checar_e_atualizar_galeria(force=False):
            """Render only .ZIP dataset archives in the gallery without page reload."""
            nonlocal last_known_zips

            if not os.path.exists(capture_dir):
                current_zips = []
            else:
                current_zips = [f for f in os.listdir(capture_dir) if f.endswith('.zip')]
                current_zips.sort(key=lambda f: os.path.getmtime(os.path.join(capture_dir, f)), reverse=True)

            if not force and current_zips == last_known_zips:
                return

            last_known_zips = current_zips

            gallery_container.clear()
            with gallery_container:
                if not current_zips:
                    with ui.column().classes('w-full h-full items-center justify-center text-slate-400 gap-2 py-10'):
                        ui.icon('folder_zip', size='lg')
                        ui.label('No ZIP datasets recorded yet').classes('text-sm')
                else:
                    with ui.grid().classes('grid-cols-1 sm:grid-cols-2 gap-3 w-full'):
                        for zip_file in current_zips:
                            zip_full = os.path.join(capture_dir, zip_file)
                            file_count, has_ros2 = _inspect_zip_summary(zip_full)

                            with ui.card().classes('p-2 shadow-xs border border-amber-200 rounded-lg overflow-hidden bg-white flex flex-col justify-between'):
                                thumb_file = zip_file.replace('.zip', '_thumb.jpg')
                                thumb_path = os.path.join(capture_dir, thumb_file)

                                if os.path.exists(thumb_path):
                                    ui.image(f'/captures/{thumb_file}').classes('w-full h-32 object-cover rounded')
                                else:
                                    with ui.column().classes('w-full h-32 bg-amber-950 rounded items-center justify-center text-amber-300 gap-1'):
                                        ui.icon('folder_zip', size='md')
                                        ui.label('Dataset Archive (.ZIP)').classes('text-[11px] text-amber-200')

                                is_aligned = (
                                    ("aligned" in zip_file and "unaligned" not in zip_file)
                                    or ("alinhado" in zip_file and "desalinhado" not in zip_file)
                                )
                                tipo_label = "Aligned" if is_aligned else "Unaligned"

                                with ui.row().classes('w-full items-center justify-between mt-2 px-1'):
                                    with ui.column().classes('gap-0 max-w-[135px]'):
                                        ui.label(zip_file).classes('text-[10px] text-slate-700 truncate font-mono font-medium').tooltip(zip_file)
                                        with ui.row().classes('items-center gap-1'):
                                            ui.label(f'{tipo_label} • {file_count} files').classes('text-[9px] text-amber-800')
                                            if has_ros2:
                                                ui.badge('ROS 2', color='blue-6').props('dense').classes('text-[8px] px-1')

                                    with ui.row().classes('gap-1'):
                                        ui.button(icon='info', on_click=lambda z=zip_file: mostrar_propriedades_zip(z)) \
                                            .props('flat round dense size=xs color=blue-500').tooltip('Inspect archive contents')
                                        ui.button(icon='download', on_click=lambda z=zip_file: ui.download(os.path.join(capture_dir, z), z)) \
                                            .props('unelevated round dense size=xs color=amber-700').tooltip('Download .ZIP Archive')
                                        ui.button(icon='delete', on_click=lambda z=zip_file: deletar_zip(z)) \
                                            .props('flat round dense size=xs color=red-500').tooltip('Delete')

        # Synchronization and lightweight polling timers
        ui.timer(0.5, sincronizar_status_ui)
        ui.timer(3.0, lambda: checar_e_atualizar_galeria(force=False))
        ui.timer(3.0, lambda: atualizar_topicos_ros2(force=False))
        ui.timer(0.1, lambda: (checar_e_atualizar_galeria(force=True), atualizar_topicos_ros2(force=True)), once=True)
