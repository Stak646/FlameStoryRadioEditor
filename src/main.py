from __future__ import annotations

import copy
import queue
import sys
import threading
import tkinter as tk
import uuid
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, Optional

from radio_parser import dumps_radio, load_radio_file, normalize_path, slugify
from radio_scanner import FolderScanner, ScanResult, StationFolderInfo

try:
    from PIL import Image, ImageOps, ImageTk
except Exception:  # pragma: no cover
    Image = None
    ImageOps = None
    ImageTk = None

APP_TITLE = 'Flame Story Radio Editor EXE Source'
POLL_MS = 2000
LIST_ICON_SIZE = 28
PREVIEW_ICON_SIZE = 112


def app_base_dir() -> Path:
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


class RadioEditorApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry('1700x980')
        self.minsize(1360, 860)

        self.workspace_root = app_base_dir()
        self.scanner = FolderScanner(self.workspace_root)
        self.scan_result: Optional[ScanResult] = None
        self.scan_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.scan_thread: Optional[threading.Thread] = None
        self.scan_in_progress = False
        self.last_snapshot = ''
        self.last_loaded_dat_mtime: Optional[int] = None

        self.station_records: list[Dict[str, Any]] = []
        self.selected_station_uid: Optional[str] = None
        self.selected_track_index: Optional[int] = None
        self.dirty = False
        self.suspend_var_events = False
        self._drag_station_uid: Optional[str] = None
        self._drag_track_index: Optional[int] = None
        self._list_icon_cache: dict[str, tk.PhotoImage] = {}
        self._preview_icon_cache: dict[str, tk.PhotoImage] = {}
        self._placeholder_icons: dict[tuple[int, str], tk.PhotoImage] = {}

        self._configure_style()
        self._build_ui()
        self._set_status('Готово. Ищу radio.dat и папку data/radio...')
        self.after(100, lambda: self.start_scan(force_reload=True))
        self.after(250, self._pump_scan_queue)
        self.after(POLL_MS, self._watch_tick)

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _configure_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use('clam')
        except tk.TclError:
            pass

        bg = '#f5f7fb'
        panel = '#ffffff'
        accent = '#2563eb'
        text = '#0f172a'
        muted = '#64748b'
        ok = '#0f766e'
        warn = '#b45309'
        bad = '#b91c1c'

        self.configure(bg=bg)
        style.configure('.', font=('Segoe UI', 10), background=bg, foreground=text)
        style.configure('TFrame', background=bg)
        style.configure('Panel.TFrame', background=panel)
        style.configure('Card.TFrame', background=panel, relief='flat')
        style.configure('TLabelframe', background=bg)
        style.configure('TLabelframe.Label', font=('Segoe UI', 11, 'bold'), foreground=text)
        style.configure('TLabel', background=bg, foreground=text)
        style.configure('Panel.TLabel', background=panel, foreground=text)
        style.configure('Muted.TLabel', background=bg, foreground=muted)
        style.configure('PanelMuted.TLabel', background=panel, foreground=muted)
        style.configure('Header.TLabel', background=bg, foreground=text, font=('Segoe UI', 11, 'bold'))
        style.configure('Title.TLabel', background=bg, foreground=text, font=('Segoe UI', 14, 'bold'))
        style.configure('CardTitle.TLabel', background=panel, foreground=muted, font=('Segoe UI', 9, 'bold'))
        style.configure('CardValue.TLabel', background=panel, foreground=text, font=('Segoe UI', 16, 'bold'))
        style.configure('Good.TLabel', background=bg, foreground=ok)
        style.configure('Warn.TLabel', background=bg, foreground=warn)
        style.configure('Danger.TLabel', background=bg, foreground=bad)
        style.configure('PanelGood.TLabel', background=panel, foreground=ok)
        style.configure('PanelWarn.TLabel', background=panel, foreground=warn)
        style.configure('PanelDanger.TLabel', background=panel, foreground=bad)

        style.configure('Accent.TButton', font=('Segoe UI', 10, 'bold'))
        style.map('Accent.TButton', background=[('active', '#1d4ed8')], foreground=[('active', '#ffffff')])
        style.configure('Station.Treeview', rowheight=34, background=panel, fieldbackground=panel)
        style.configure('Station.Treeview.Heading', font=('Segoe UI', 10, 'bold'))
        style.configure('Track.Treeview', rowheight=28, background=panel, fieldbackground=panel)
        style.configure('Track.Treeview.Heading', font=('Segoe UI', 10, 'bold'))
        style.configure('TEntry', padding=6)
        style.configure('TCombobox', padding=4)
        style.configure('TCheckbutton', background=bg)

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        top = ttk.Frame(self, padding=12)
        top.grid(row=0, column=0, sticky='nsew')
        top.columnconfigure(1, weight=1)

        ttk.Label(top, text='Flame Story Radio Editor', style='Title.TLabel').grid(row=0, column=0, columnspan=6, sticky='w')
        ttk.Label(top, text='Папки на диске и radio.dat редактируются в одном окне. Станции из папок не включаются в radio.dat сами по себе.', style='Muted.TLabel').grid(row=1, column=0, columnspan=6, sticky='w', pady=(2, 10))

        ttk.Label(top, text='Рабочая папка:', style='Header.TLabel').grid(row=2, column=0, sticky='w')
        self.workspace_var = tk.StringVar(value=str(self.workspace_root))
        ttk.Entry(top, textvariable=self.workspace_var).grid(row=2, column=1, sticky='ew', padx=(8, 8))
        ttk.Button(top, text='Выбрать папку', command=self.choose_workspace).grid(row=2, column=2, padx=(0, 6))
        ttk.Button(top, text='Пересканировать', command=self.start_scan).grid(row=2, column=3, padx=(0, 6))
        ttk.Button(top, text='Сохранить radio.dat', command=self.save_radio_dat, style='Accent.TButton').grid(row=2, column=4)

        self.auto_add_stations_var = tk.BooleanVar(value=False)
        self.auto_add_tracks_var = tk.BooleanVar(value=False)
        self.auto_reload_dat_var = tk.BooleanVar(value=True)
        self.station_filter_var = tk.StringVar(value='Все')
        self.search_var = tk.StringVar(value='')

        options = ttk.Frame(top)
        options.grid(row=3, column=0, columnspan=6, sticky='ew', pady=(12, 0))
        options.columnconfigure(4, weight=1)
        ttk.Checkbutton(options, text='Автодобавлять новые станции в radio.dat', variable=self.auto_add_stations_var).grid(row=0, column=0, sticky='w')
        ttk.Checkbutton(options, text='Автодобавлять новые треки в существующие станции', variable=self.auto_add_tracks_var).grid(row=0, column=1, sticky='w', padx=(14, 0))
        ttk.Checkbutton(options, text='Автоперечитывать radio.dat, если файл изменился на диске', variable=self.auto_reload_dat_var).grid(row=0, column=2, sticky='w', padx=(14, 0))
        ttk.Label(options, text='Фильтр:', style='Muted.TLabel').grid(row=0, column=3, sticky='e', padx=(18, 6))
        filter_combo = ttk.Combobox(options, textvariable=self.station_filter_var, state='readonly', width=20,
                                    values=['Все', 'В radio.dat', 'Не в radio.dat', 'Проблемные', 'Без иконки'])
        filter_combo.grid(row=0, column=4, sticky='w')
        filter_combo.bind('<<ComboboxSelected>>', lambda _e: self.refresh_station_list())

        ttk.Label(options, text='Поиск:', style='Muted.TLabel').grid(row=0, column=5, sticky='e', padx=(18, 6))
        search = ttk.Entry(options, textvariable=self.search_var, width=28)
        search.grid(row=0, column=6, sticky='w')
        search.bind('<KeyRelease>', lambda _e: self.refresh_station_list())

        ttk.Label(top, text='Новые станции из папок появляются в списке как «Не в radio.dat». В radio.dat они попадут только после ручного включения или если явно включить авто-добавление.', style='Muted.TLabel').grid(row=4, column=0, columnspan=6, sticky='w', pady=(4, 0))

        content = ttk.Panedwindow(self, orient='horizontal')
        content.grid(row=1, column=0, sticky='nsew', padx=12, pady=(0, 0))

        left = ttk.Frame(content, style='Panel.TFrame', padding=10)
        left.columnconfigure(0, weight=1)
        left.rowconfigure(2, weight=1)
        content.add(left, weight=2)

        list_header = ttk.Frame(left, style='Panel.TFrame')
        list_header.grid(row=0, column=0, sticky='ew')
        list_header.columnconfigure(0, weight=1)
        ttk.Label(list_header, text='Станции', style='Header.TLabel').grid(row=0, column=0, sticky='w')
        ttk.Label(list_header, text='Иконки показаны прямо в списке. Двойной клик — включить/выключить. Перетаскивание — сменить порядок.', style='PanelMuted.TLabel').grid(row=1, column=0, sticky='w', pady=(2, 8))

        station_actions = ttk.Frame(left, style='Panel.TFrame')
        station_actions.grid(row=1, column=0, sticky='ew', pady=(0, 8))
        ttk.Button(station_actions, text='Вкл/Выкл', command=self.toggle_selected_station_enabled).pack(side='left')
        ttk.Button(station_actions, text='Вверх', command=lambda: self.move_selected_station(-1)).pack(side='left', padx=(6, 0))
        ttk.Button(station_actions, text='Вниз', command=lambda: self.move_selected_station(1)).pack(side='left', padx=(6, 0))
        ttk.Button(station_actions, text='Из папки', command=self.sync_selected_station_from_scan).pack(side='left', padx=(6, 0))
        ttk.Button(station_actions, text='+ Пустая', command=self.add_station).pack(side='left', padx=(6, 0))
        ttk.Button(station_actions, text='Удалить', command=self.remove_station).pack(side='left', padx=(6, 0))

        station_columns = ('dat', 'name', 'folder', 'tracks', 'state')
        self.station_tree = ttk.Treeview(left, columns=station_columns, show='tree headings', style='Station.Treeview', selectmode='browse')
        self.station_tree.grid(row=2, column=0, sticky='nsew')
        self.station_tree.heading('#0', text='Станция')
        self.station_tree.heading('dat', text='DAT')
        self.station_tree.heading('name', text='tech name')
        self.station_tree.heading('folder', text='Папка')
        self.station_tree.heading('tracks', text='Треки')
        self.station_tree.heading('state', text='Статус')
        self.station_tree.column('#0', width=250, anchor='w')
        self.station_tree.column('dat', width=70, anchor='center')
        self.station_tree.column('name', width=150, anchor='w')
        self.station_tree.column('folder', width=170, anchor='w')
        self.station_tree.column('tracks', width=70, anchor='center')
        self.station_tree.column('state', width=220, anchor='w')
        station_scroll = ttk.Scrollbar(left, orient='vertical', command=self.station_tree.yview)
        station_scroll.grid(row=2, column=1, sticky='ns')
        self.station_tree.configure(yscrollcommand=station_scroll.set)
        self.station_tree.bind('<<TreeviewSelect>>', self.on_station_selected)
        self.station_tree.bind('<Double-1>', lambda _e: self.toggle_selected_station_enabled())
        self.station_tree.bind('<ButtonPress-1>', self.on_station_drag_start)
        self.station_tree.bind('<B1-Motion>', self.on_station_drag_motion)
        self.station_tree.bind('<ButtonRelease-1>', self.on_station_drag_end)
        self.station_tree.tag_configure('enabled', foreground='#0f172a')
        self.station_tree.tag_configure('disabled', foreground='#64748b')
        self.station_tree.tag_configure('problem', foreground='#b45309')
        self.station_tree.tag_configure('missing', foreground='#b91c1c')

        right = ttk.Frame(content, style='Panel.TFrame', padding=10)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(2, weight=1)
        content.add(right, weight=3)

        cards = ttk.Frame(right, style='Panel.TFrame')
        cards.grid(row=0, column=0, sticky='ew')
        for i in range(4):
            cards.columnconfigure(i, weight=1)
        self.card_enabled_var = tk.StringVar(value='0')
        self.card_disabled_var = tk.StringVar(value='0')
        self.card_missing_var = tk.StringVar(value='0')
        self.card_icons_var = tk.StringVar(value='0')
        self._build_stat_card(cards, 0, 'В radio.dat', self.card_enabled_var)
        self._build_stat_card(cards, 1, 'Не в radio.dat', self.card_disabled_var)
        self._build_stat_card(cards, 2, 'Проблемные треки', self.card_missing_var)
        self._build_stat_card(cards, 3, 'Без иконки', self.card_icons_var)

        note_row = ttk.Frame(right, style='Panel.TFrame')
        note_row.grid(row=1, column=0, sticky='ew', pady=(10, 10))
        ttk.Label(note_row, text='Слева редактируется состав station list, справа — подробности станции и порядок её треков.', style='PanelMuted.TLabel').pack(side='left')

        detail_pane = ttk.Panedwindow(right, orient='vertical')
        detail_pane.grid(row=2, column=0, sticky='nsew')

        station_box = ttk.LabelFrame(detail_pane, text='Станция', padding=12)
        station_box.columnconfigure(2, weight=1)
        detail_pane.add(station_box, weight=2)

        preview_col = ttk.Frame(station_box, style='Panel.TFrame')
        preview_col.grid(row=0, column=0, rowspan=7, sticky='nw', padx=(0, 16))
        self.icon_preview_label = ttk.Label(preview_col, style='Panel.TLabel', anchor='center', relief='solid', width=18)
        self.icon_preview_label.grid(row=0, column=0, sticky='nsew')
        ttk.Button(preview_col, text='Выбрать иконку', command=self.choose_icon_for_station).grid(row=1, column=0, sticky='ew', pady=(8, 0))
        ttk.Button(preview_col, text='Иконка из папки', command=self.apply_scan_icon_to_station).grid(row=2, column=0, sticky='ew', pady=(6, 0))

        self.station_enabled_var = tk.BooleanVar(value=False)
        self.station_state_var = tk.StringVar(value='')
        self.station_name_var = tk.StringVar()
        self.station_display_var = tk.StringVar()
        self.station_icon_var = tk.StringVar()
        self.station_folder_hint_var = tk.StringVar(value='')
        self.station_problem_var = tk.StringVar(value='')

        ttk.Checkbutton(station_box, text='Включена в radio.dat', variable=self.station_enabled_var, command=self.apply_station_enabled_checkbox).grid(row=0, column=1, sticky='w')
        ttk.Label(station_box, textvariable=self.station_state_var, style='PanelMuted.TLabel').grid(row=0, column=2, sticky='w')
        ttk.Label(station_box, text='name', style='Panel.TLabel').grid(row=1, column=1, sticky='w', pady=(10, 0))
        e = ttk.Entry(station_box, textvariable=self.station_name_var)
        e.grid(row=1, column=2, sticky='ew', pady=(10, 0))
        e.bind('<FocusOut>', lambda _e: self.apply_station_edits())
        ttk.Label(station_box, text='displayName', style='Panel.TLabel').grid(row=2, column=1, sticky='w', pady=(8, 0))
        e = ttk.Entry(station_box, textvariable=self.station_display_var)
        e.grid(row=2, column=2, sticky='ew', pady=(8, 0))
        e.bind('<FocusOut>', lambda _e: self.apply_station_edits())
        ttk.Label(station_box, text='icon', style='Panel.TLabel').grid(row=3, column=1, sticky='w', pady=(8, 0))
        e = ttk.Entry(station_box, textvariable=self.station_icon_var)
        e.grid(row=3, column=2, sticky='ew', pady=(8, 0))
        e.bind('<FocusOut>', lambda _e: self.apply_station_edits())
        ttk.Label(station_box, text='Папка / связь', style='Panel.TLabel').grid(row=4, column=1, sticky='w', pady=(8, 0))
        ttk.Label(station_box, textvariable=self.station_folder_hint_var, style='PanelMuted.TLabel', wraplength=650).grid(row=4, column=2, sticky='w', pady=(8, 0))
        ttk.Label(station_box, text='Проблемы', style='Panel.TLabel').grid(row=5, column=1, sticky='nw', pady=(8, 0))
        ttk.Label(station_box, textvariable=self.station_problem_var, style='PanelWarn.TLabel', wraplength=650).grid(row=5, column=2, sticky='w', pady=(8, 0))

        station_btns = ttk.Frame(station_box, style='Panel.TFrame')
        station_btns.grid(row=6, column=1, columnspan=2, sticky='w', pady=(12, 0))
        ttk.Button(station_btns, text='Применить', command=self.apply_station_edits).pack(side='left')
        ttk.Button(station_btns, text='Вкл/Выкл', command=self.toggle_selected_station_enabled).pack(side='left', padx=(6, 0))
        ttk.Button(station_btns, text='Обновить из папки', command=self.sync_selected_station_from_scan).pack(side='left', padx=(6, 0))

        tracks_box = ttk.LabelFrame(detail_pane, text='Треки станции', padding=12)
        tracks_box.columnconfigure(0, weight=1)
        tracks_box.rowconfigure(1, weight=1)
        detail_pane.add(tracks_box, weight=3)

        track_actions = ttk.Frame(tracks_box, style='Panel.TFrame')
        track_actions.grid(row=0, column=0, sticky='ew', pady=(0, 8))
        ttk.Button(track_actions, text='+ Трек', command=self.add_track).pack(side='left')
        ttk.Button(track_actions, text='- Трек', command=self.remove_track).pack(side='left', padx=(6, 0))
        ttk.Button(track_actions, text='Вверх', command=lambda: self.move_selected_track(-1)).pack(side='left', padx=(6, 0))
        ttk.Button(track_actions, text='Вниз', command=lambda: self.move_selected_track(1)).pack(side='left', padx=(6, 0))
        ttk.Button(track_actions, text='Длина из файла', command=self.sync_selected_track_length).pack(side='left', padx=(6, 0))
        ttk.Label(track_actions, text='Треки можно перетаскивать мышкой для смены порядка.', style='PanelMuted.TLabel').pack(side='right')

        track_columns = ('name', 'filename', 'volume', 'length', 'status')
        self.track_tree = ttk.Treeview(tracks_box, columns=track_columns, show='headings', style='Track.Treeview', selectmode='browse')
        self.track_tree.grid(row=1, column=0, sticky='nsew')
        self.track_tree.heading('name', text='name')
        self.track_tree.heading('filename', text='filename')
        self.track_tree.heading('volume', text='volume')
        self.track_tree.heading('length', text='length ms')
        self.track_tree.heading('status', text='status')
        self.track_tree.column('name', width=90, anchor='center')
        self.track_tree.column('filename', width=700, anchor='w')
        self.track_tree.column('volume', width=90, anchor='center')
        self.track_tree.column('length', width=110, anchor='center')
        self.track_tree.column('status', width=120, anchor='center')
        track_scroll = ttk.Scrollbar(tracks_box, orient='vertical', command=self.track_tree.yview)
        track_scroll.grid(row=1, column=1, sticky='ns')
        self.track_tree.configure(yscrollcommand=track_scroll.set)
        self.track_tree.bind('<<TreeviewSelect>>', self.on_track_selected)
        self.track_tree.bind('<ButtonPress-1>', self.on_track_drag_start)
        self.track_tree.bind('<B1-Motion>', self.on_track_drag_motion)
        self.track_tree.bind('<ButtonRelease-1>', self.on_track_drag_end)

        detail_box = ttk.LabelFrame(tracks_box, text='Выбранный трек', padding=10)
        detail_box.grid(row=2, column=0, columnspan=2, sticky='ew', pady=(10, 0))
        detail_box.columnconfigure(1, weight=1)

        self.track_name_var = tk.StringVar()
        self.track_filename_var = tk.StringVar()
        self.track_volume_var = tk.StringVar()
        self.track_length_var = tk.StringVar()
        self.track_status_var = tk.StringVar(value='')

        ttk.Label(detail_box, text='name').grid(row=0, column=0, sticky='w')
        e = ttk.Entry(detail_box, textvariable=self.track_name_var)
        e.grid(row=0, column=1, sticky='ew', padx=(8, 8))
        e.bind('<FocusOut>', lambda _e: self.apply_track_edits())
        ttk.Label(detail_box, text='filename').grid(row=1, column=0, sticky='w', pady=(8, 0))
        e = ttk.Entry(detail_box, textvariable=self.track_filename_var)
        e.grid(row=1, column=1, sticky='ew', padx=(8, 8), pady=(8, 0))
        e.bind('<FocusOut>', lambda _e: self.apply_track_edits())
        ttk.Label(detail_box, text='volume').grid(row=2, column=0, sticky='w', pady=(8, 0))
        e = ttk.Entry(detail_box, textvariable=self.track_volume_var)
        e.grid(row=2, column=1, sticky='ew', padx=(8, 8), pady=(8, 0))
        e.bind('<FocusOut>', lambda _e: self.apply_track_edits())
        ttk.Label(detail_box, text='length').grid(row=3, column=0, sticky='w', pady=(8, 0))
        e = ttk.Entry(detail_box, textvariable=self.track_length_var)
        e.grid(row=3, column=1, sticky='ew', padx=(8, 8), pady=(8, 0))
        e.bind('<FocusOut>', lambda _e: self.apply_track_edits())

        track_detail_btns = ttk.Frame(detail_box)
        track_detail_btns.grid(row=0, column=2, rowspan=4, sticky='ns')
        ttk.Button(track_detail_btns, text='Применить', command=self.apply_track_edits).pack(fill='x')
        ttk.Button(track_detail_btns, text='Из файла', command=self.pick_track_file_for_selected_track).pack(fill='x', pady=(8, 0))
        ttk.Button(track_detail_btns, text='Длина из файла', command=self.sync_selected_track_length).pack(fill='x', pady=(8, 0))
        ttk.Label(detail_box, textvariable=self.track_status_var, style='PanelMuted.TLabel').grid(row=4, column=0, columnspan=3, sticky='w', pady=(10, 0))

        bottom = ttk.Frame(self, padding=(12, 8, 12, 12))
        bottom.grid(row=2, column=0, sticky='ew')
        bottom.columnconfigure(0, weight=1)
        self.summary_var = tk.StringVar(value='')
        self.status_var = tk.StringVar(value='')
        ttk.Label(bottom, textvariable=self.summary_var).grid(row=0, column=0, sticky='w')
        ttk.Label(bottom, textvariable=self.status_var, style='Muted.TLabel').grid(row=1, column=0, sticky='w', pady=(4, 0))

    def _build_stat_card(self, parent: ttk.Frame, column: int, title: str, variable: tk.StringVar) -> None:
        frame = ttk.Frame(parent, style='Card.TFrame', padding=12)
        frame.grid(row=0, column=column, sticky='ew', padx=(0 if column == 0 else 6, 0))
        ttk.Label(frame, text=title, style='CardTitle.TLabel').pack(anchor='w')
        ttk.Label(frame, textvariable=variable, style='CardValue.TLabel').pack(anchor='w', pady=(6, 0))

    # ------------------------------------------------------------------
    # General helpers
    # ------------------------------------------------------------------
    def _set_status(self, text: str) -> None:
        self.status_var.set(text)

    def mark_dirty(self) -> None:
        self.dirty = True
        self.refresh_summary()

    def _new_record(self, station: Dict[str, Any], enabled: bool, source: str) -> Dict[str, Any]:
        return {
            'uid': uuid.uuid4().hex,
            'enabled': bool(enabled),
            'station': copy.deepcopy(station),
            'source': source,
            'folder_key': '',
        }

    def station_from_folder(self, folder: StationFolderInfo) -> Dict[str, Any]:
        tracks = []
        for index, info in enumerate(folder.tracks, start=1):
            tracks.append(
                {
                    'name': str(index),
                    'filename': normalize_path(info.relative_path),
                    'volume': '1.0',
                    'length': str(info.duration_ms),
                }
            )
        return {
            'name': slugify(folder.folder_name),
            'displayName': folder.folder_name,
            'icon': folder.icon_path or '',
            'tracks': tracks,
        }

    def resolve_media_path(self, value: str | None) -> Optional[Path]:
        rel = normalize_path(value)
        if not rel:
            return None
        candidate = Path(rel)
        if candidate.is_absolute() and candidate.exists():
            return candidate
        search_roots: list[Path] = []
        if self.scan_result:
            search_roots.append(Path(self.scan_result.radio_dir))
            search_roots.append(Path(self.scan_result.workspace_root))
        search_roots.append(self.workspace_root)
        for root in search_roots:
            full = root / rel
            if full.exists():
                return full
        return None

    def _current_record(self) -> Optional[Dict[str, Any]]:
        if not self.station_records:
            return None
        if self.selected_station_uid:
            for record in self.station_records:
                if record['uid'] == self.selected_station_uid:
                    return record
        self.selected_station_uid = self.station_records[0]['uid']
        return self.station_records[0]

    def _current_station(self) -> Optional[Dict[str, Any]]:
        record = self._current_record()
        return record['station'] if record else None

    def _current_track(self) -> Optional[Dict[str, Any]]:
        station = self._current_station()
        if not station:
            return None
        tracks = station.get('tracks', [])
        if self.selected_track_index is None or self.selected_track_index < 0 or self.selected_track_index >= len(tracks):
            return None
        return tracks[self.selected_track_index]

    def _folder_by_key(self, key: str) -> Optional[StationFolderInfo]:
        if not self.scan_result or not key:
            return None
        for folder in self.scan_result.folders:
            if folder.folder_name.lower() == key.lower():
                return folder
        return None

    def _match_folder_for_station(self, station: Dict[str, Any]) -> Optional[StationFolderInfo]:
        if not self.scan_result:
            return None
        icon_folder = normalize_path(station.get('icon', '')).split('/')[0].lower() if station.get('icon') else ''
        track_folder = ''
        tracks = station.get('tracks', [])
        if tracks:
            track_folder = normalize_path(tracks[0].get('filename', '')).split('/')[0].lower()
        station_name = (station.get('name') or '').lower()
        display_name = (station.get('displayName') or '').lower()
        for folder in self.scan_result.folders:
            folder_key = folder.folder_name.lower()
            if station_name == folder_key or slugify(folder.folder_name) == station_name:
                return folder
            if display_name == folder_key:
                return folder
            if icon_folder == folder_key or track_folder == folder_key:
                return folder
        return None

    def _record_folder(self, record: Dict[str, Any]) -> Optional[StationFolderInfo]:
        folder = self._folder_by_key(record.get('folder_key', ''))
        if folder:
            return folder
        folder = self._match_folder_for_station(record['station'])
        if folder:
            record['folder_key'] = folder.folder_name
        return folder

    def _iter_enabled_for_save(self) -> list[Dict[str, Any]]:
        return [copy.deepcopy(record['station']) for record in self.station_records if record.get('enabled')]

    def _update_record_folder_links(self) -> None:
        if not self.scan_result:
            return
        for record in self.station_records:
            folder = self._match_folder_for_station(record['station'])
            record['folder_key'] = folder.folder_name if folder else ''

    def _station_has_icon(self, record: Dict[str, Any]) -> bool:
        station = record['station']
        if self.resolve_media_path(station.get('icon', '')):
            return True
        folder = self._record_folder(record)
        return bool(folder and folder.icon_path and self.resolve_media_path(folder.icon_path))

    def _record_missing_tracks(self, record: Dict[str, Any]) -> int:
        if not self.scan_result:
            return 0
        count = 0
        for track in record['station'].get('tracks', []):
            rel = normalize_path(track.get('filename', ''))
            if rel and rel.lower() not in self.scan_result.audio_files:
                count += 1
        return count

    def _record_state_text(self, record: Dict[str, Any]) -> str:
        folder = self._record_folder(record)
        parts: list[str] = []
        parts.append('В radio.dat' if record.get('enabled') else 'Не в radio.dat')
        parts.append('папка найдена' if folder else 'без папки')
        missing = self._record_missing_tracks(record)
        if missing:
            parts.append(f'нет треков: {missing}')
        if not self._station_has_icon(record):
            parts.append('без иконки')
        return ' • '.join(parts)

    def _record_problem_text(self, record: Dict[str, Any]) -> str:
        messages: list[str] = []
        folder = self._record_folder(record)
        if not folder:
            messages.append('Папка станции на диске не найдена.')
        missing = self._record_missing_tracks(record)
        if missing:
            messages.append(f'Не найдено треков на диске: {missing}.')
        if not self._station_has_icon(record):
            messages.append('Иконка не найдена.')
        if not record['station'].get('tracks'):
            messages.append('У станции нет треков.')
        return ' '.join(messages) if messages else 'Проблем не найдено.'

    def _make_placeholder(self, size: int, tone: str) -> tk.PhotoImage:
        key = (size, tone)
        cached = self._placeholder_icons.get(key)
        if cached is not None:
            return cached
        if Image is not None:
            rgb = {'gray': (226, 232, 240), 'blue': (219, 234, 254), 'red': (254, 226, 226)}.get(tone, (226, 232, 240))
            image = Image.new('RGBA', (size, size), rgb + (255,))
            result = ImageTk.PhotoImage(image)
        else:
            result = tk.PhotoImage(width=size, height=size)
        self._placeholder_icons[key] = result
        return result

    def _icon_for_record(self, record: Dict[str, Any], size: int) -> tk.PhotoImage:
        station = record['station']
        icon_value = station.get('icon', '')
        folder = self._record_folder(record)
        candidate = icon_value or (folder.icon_path if folder else '')
        path = self.resolve_media_path(candidate)
        if not path:
            tone = 'red' if not self._station_has_icon(record) else 'gray'
            return self._make_placeholder(size, tone)
        cache = self._preview_icon_cache if size >= PREVIEW_ICON_SIZE else self._list_icon_cache
        cache_key = f'{size}:{path}'
        if cache_key in cache:
            return cache[cache_key]
        if Image is None or ImageTk is None:
            image = self._make_placeholder(size, 'blue')
            cache[cache_key] = image
            return image
        try:
            img = Image.open(path).convert('RGBA')
            img = ImageOps.contain(img, (size, size)) if ImageOps else img
            canvas = Image.new('RGBA', (size, size), (255, 255, 255, 0))
            x = (size - img.width) // 2
            y = (size - img.height) // 2
            canvas.paste(img, (x, y), img)
            photo = ImageTk.PhotoImage(canvas)
            cache[cache_key] = photo
            return photo
        except Exception:
            photo = self._make_placeholder(size, 'gray')
            cache[cache_key] = photo
            return photo

    # ------------------------------------------------------------------
    # Load / save / scanning
    # ------------------------------------------------------------------
    def load_radio_from_disk(self) -> bool:
        radio_dat = Path(self.scanner.radio_dat_path)
        if not radio_dat.exists():
            return False
        try:
            model = load_radio_file(radio_dat)
            self.station_records = [self._new_record(station, True, 'dat') for station in model.get('radio', [])]
            self.last_loaded_dat_mtime = radio_dat.stat().st_mtime_ns
            self.dirty = False
            self.selected_track_index = None
            self._set_status(f'Загружен {radio_dat}')
            self._reconcile_with_scan()
            return True
        except Exception as exc:
            messagebox.showwarning('radio.dat', f'Не удалось загрузить radio.dat:\n{exc}')
            self._set_status(f'Ошибка загрузки radio.dat: {exc}')
            return False

    def save_radio_dat(self) -> None:
        try:
            self.apply_station_edits()
            self.apply_track_edits()
            radio_dat = Path(self.scanner.radio_dat_path)
            payload = {'radio': self._iter_enabled_for_save()}
            radio_dat.write_text(dumps_radio(payload), encoding='utf-8')
            self.dirty = False
            self.last_loaded_dat_mtime = radio_dat.stat().st_mtime_ns
            self.last_snapshot = ''
            self.refresh_all()
            self._set_status(f'Сохранено: {radio_dat}')
        except Exception as exc:
            messagebox.showerror('Сохранение', f'Не удалось сохранить radio.dat:\n{exc}')
            self._set_status(f'Ошибка сохранения: {exc}')

    def choose_workspace(self) -> None:
        path = filedialog.askdirectory(initialdir=str(self.workspace_root), title='Выбери папку игры или data/radio')
        if not path:
            return
        self.workspace_root = Path(path)
        self.workspace_var.set(str(self.workspace_root))
        self.scanner = FolderScanner(self.workspace_root)
        self.scan_result = None
        self.last_snapshot = ''
        self.last_loaded_dat_mtime = None
        self.start_scan(force_reload=True)

    def start_scan(self, force_reload: bool = False) -> None:
        if self.scan_in_progress:
            return
        self.scan_in_progress = True
        self._set_status('Сканирую папки, треки, длины и иконки...')

        def worker() -> None:
            try:
                scanner = FolderScanner(self.workspace_root)
                result = scanner.scan()
                self.scan_queue.put(('result', (result, force_reload)))
            except Exception as exc:
                self.scan_queue.put(('error', exc))

        self.scan_thread = threading.Thread(target=worker, daemon=True)
        self.scan_thread.start()

    def _pump_scan_queue(self) -> None:
        try:
            while True:
                kind, payload = self.scan_queue.get_nowait()
                self.scan_in_progress = False
                if kind == 'error':
                    self._set_status(f'Ошибка скана: {payload}')
                else:
                    result, force_reload = payload
                    self.on_scan_ready(result, force_reload)
        except queue.Empty:
            pass
        self.after(250, self._pump_scan_queue)

    def _watch_tick(self) -> None:
        try:
            snapshot = FolderScanner(self.workspace_root).compute_snapshot()
            if snapshot != self.last_snapshot and not self.scan_in_progress:
                self.start_scan()
        except Exception:
            pass
        self.after(POLL_MS, self._watch_tick)

    def on_scan_ready(self, result: ScanResult, force_reload: bool = False) -> None:
        self.scan_result = result
        self.scanner = FolderScanner(result.workspace_root)
        self.workspace_root = Path(result.workspace_root)
        self.workspace_var.set(result.workspace_root)
        self.last_snapshot = result.snapshot

        disk_changed = False
        radio_dat = Path(result.radio_dat_path)
        if radio_dat.exists():
            current_mtime = radio_dat.stat().st_mtime_ns
            disk_changed = self.last_loaded_dat_mtime is None or current_mtime != self.last_loaded_dat_mtime

        if force_reload or (self.auto_reload_dat_var.get() and disk_changed and not self.dirty):
            loaded = self.load_radio_from_disk()
            if not loaded:
                self.station_records = []

        if not self.station_records:
            self._reconcile_with_scan(initial_only=True)
        else:
            self._reconcile_with_scan()

        self.refresh_all()
        station_count = len(result.folders)
        track_count = sum(len(folder.tracks) for folder in result.folders)
        self._set_status(f'Скан завершён. Папок: {station_count}, треков: {track_count}, radio.dat: {result.radio_dat_path}')

    def _reconcile_with_scan(self, initial_only: bool = False) -> None:
        if not self.scan_result:
            return
        self._update_record_folder_links()
        matched_keys: set[str] = set()

        for record in self.station_records:
            station = record['station']
            folder = self._record_folder(record)
            if not folder:
                continue
            matched_keys.add(folder.folder_name.lower())
            if folder.icon_path and (not station.get('icon') or normalize_path(station.get('icon', '')).lower().endswith('/icon.png')):
                station['icon'] = folder.icon_path
            for track in station.get('tracks', []):
                rel = normalize_path(track.get('filename', ''))
                if not rel:
                    continue
                info = self.scan_result.audio_files.get(rel.lower())
                if info and str(info.duration_ms) != str(track.get('length', '0')):
                    track['length'] = str(info.duration_ms)
            if self.auto_add_tracks_var.get():
                existing = {normalize_path(track.get('filename', '')).lower() for track in station.get('tracks', [])}
                next_index = len(station.get('tracks', [])) + 1
                for info in folder.tracks:
                    rel = normalize_path(info.relative_path)
                    if rel.lower() in existing:
                        continue
                    station.setdefault('tracks', []).append(
                        {
                            'name': str(next_index),
                            'filename': rel,
                            'volume': '1.0',
                            'length': str(info.duration_ms),
                        }
                    )
                    next_index += 1
                    if not initial_only:
                        self.dirty = True

        existing_folder_keys = {record.get('folder_key', '').lower() for record in self.station_records if record.get('folder_key')}
        for folder in self.scan_result.folders:
            key = folder.folder_name.lower()
            if key in existing_folder_keys or key in matched_keys:
                continue
            record = self._new_record(self.station_from_folder(folder), bool(self.auto_add_stations_var.get() and not initial_only), 'scan')
            record['folder_key'] = folder.folder_name
            self.station_records.append(record)
            if record['enabled'] and not initial_only:
                self.dirty = True

        if self.station_records and not self.selected_station_uid:
            self.selected_station_uid = self.station_records[0]['uid']

    # ------------------------------------------------------------------
    # Station actions
    # ------------------------------------------------------------------
    def add_station(self) -> None:
        index = len(self.station_records) + 1
        station = {
            'name': f'station{index}',
            'displayName': f'Station {index}',
            'icon': '',
            'tracks': [],
        }
        record = self._new_record(station, True, 'manual')
        self.station_records.append(record)
        self.selected_station_uid = record['uid']
        self.selected_track_index = None
        self.mark_dirty()
        self.refresh_all()

    def remove_station(self) -> None:
        record = self._current_record()
        if not record:
            return
        title = record['station'].get('displayName') or record['station'].get('name') or 'станцию'
        if not messagebox.askyesno('Удаление', f'Удалить запись станции "{title}" из редактора?'):
            return
        idx = self.station_records.index(record)
        del self.station_records[idx]
        if self.station_records:
            self.selected_station_uid = self.station_records[max(0, min(idx, len(self.station_records) - 1))]['uid']
        else:
            self.selected_station_uid = None
        self.selected_track_index = None
        self.mark_dirty()
        self.refresh_all()

    def toggle_selected_station_enabled(self) -> None:
        record = self._current_record()
        if not record:
            return
        record['enabled'] = not bool(record.get('enabled'))
        self.station_enabled_var.set(record['enabled'])
        self.mark_dirty()
        self.refresh_all()

    def apply_station_enabled_checkbox(self) -> None:
        record = self._current_record()
        if not record:
            return
        value = bool(self.station_enabled_var.get())
        if record.get('enabled') != value:
            record['enabled'] = value
            self.mark_dirty()
            self.refresh_all()

    def move_selected_station(self, delta: int) -> None:
        record = self._current_record()
        if not record:
            return
        old_index = self.station_records.index(record)
        new_index = max(0, min(len(self.station_records) - 1, old_index + delta))
        if new_index == old_index:
            return
        self.station_records.insert(new_index, self.station_records.pop(old_index))
        self.mark_dirty()
        self.refresh_all()

    def sync_selected_station_from_scan(self) -> None:
        record = self._current_record()
        if not record:
            return
        station = record['station']
        folder = self._record_folder(record)
        if not folder:
            messagebox.showinfo('Станция', 'Для выбранной станции папка на диске не найдена.')
            return
        if folder.icon_path:
            station['icon'] = folder.icon_path
        existing = {normalize_path(track.get('filename', '')).lower() for track in station.get('tracks', [])}
        next_index = len(station.get('tracks', [])) + 1
        for info in folder.tracks:
            rel = normalize_path(info.relative_path)
            if rel.lower() in existing:
                continue
            station.setdefault('tracks', []).append(
                {
                    'name': str(next_index),
                    'filename': rel,
                    'volume': '1.0',
                    'length': str(info.duration_ms),
                }
            )
            next_index += 1
        for track in station.get('tracks', []):
            info = self.scan_result.audio_files.get(normalize_path(track.get('filename', '')).lower()) if self.scan_result else None
            if info:
                track['length'] = str(info.duration_ms)
        self.mark_dirty()
        self.refresh_all()

    def apply_scan_icon_to_station(self) -> None:
        record = self._current_record()
        if not record:
            return
        folder = self._record_folder(record)
        if not folder or not folder.icon_path:
            messagebox.showinfo('Иконка', 'Иконка в папке станции не найдена.')
            return
        record['station']['icon'] = folder.icon_path
        self.mark_dirty()
        self.refresh_all()

    def choose_icon_for_station(self) -> None:
        record = self._current_record()
        if not record:
            return
        initialdir = str(Path(self.scan_result.radio_dir)) if self.scan_result else str(self.workspace_root)
        path = filedialog.askopenfilename(
            title='Выбери иконку станции',
            initialdir=initialdir,
            filetypes=[('Images', '*.png *.jpg *.jpeg *.webp *.bmp'), ('All files', '*.*')],
        )
        if not path:
            return
        resolved = Path(path)
        rel = None
        if self.scan_result:
            try:
                rel = normalize_path(resolved.relative_to(Path(self.scan_result.radio_dir)).as_posix())
            except Exception:
                rel = None
        self.station_icon_var.set(rel or str(resolved))
        self.apply_station_edits()

    def apply_station_edits(self) -> None:
        if self.suspend_var_events:
            return
        record = self._current_record()
        if not record:
            return
        station = record['station']
        new_name = self.station_name_var.get().strip() or slugify(self.station_display_var.get())
        new_display = self.station_display_var.get().strip() or new_name
        new_icon = normalize_path(self.station_icon_var.get())
        if station.get('name') != new_name or station.get('displayName') != new_display or station.get('icon') != new_icon:
            station['name'] = new_name
            station['displayName'] = new_display
            station['icon'] = new_icon
            folder = self._match_folder_for_station(station)
            record['folder_key'] = folder.folder_name if folder else ''
            self.mark_dirty()
            self.refresh_all()

    # ------------------------------------------------------------------
    # Track actions
    # ------------------------------------------------------------------
    def add_track(self) -> None:
        record = self._current_record()
        if not record:
            return
        station = record['station']
        tracks = station.setdefault('tracks', [])
        folder = self._record_folder(record)
        default_filename = ''
        default_length = '0'
        if folder:
            existing = {normalize_path(track.get('filename', '')).lower() for track in tracks}
            candidate = next((info for info in folder.tracks if normalize_path(info.relative_path).lower() not in existing), None)
            if candidate is not None:
                default_filename = normalize_path(candidate.relative_path)
                default_length = str(candidate.duration_ms)
        track = {
            'name': str(len(tracks) + 1),
            'filename': default_filename,
            'volume': '1.0',
            'length': default_length,
        }
        tracks.append(track)
        self.selected_track_index = len(tracks) - 1
        self.mark_dirty()
        self.refresh_all()

    def remove_track(self) -> None:
        station = self._current_station()
        track = self._current_track()
        if not station or not track:
            messagebox.showinfo('Трек', 'Сначала выбери трек для удаления.')
            return
        if not messagebox.askyesno('Удаление трека', 'Удалить выбранный трек?'):
            return
        tracks = station.get('tracks', [])
        idx = self.selected_track_index or 0
        del tracks[idx]
        if tracks:
            self.selected_track_index = max(0, min(idx, len(tracks) - 1))
        else:
            self.selected_track_index = None
        self.mark_dirty()
        self.refresh_all()

    def move_selected_track(self, delta: int) -> None:
        station = self._current_station()
        if not station or self.selected_track_index is None:
            return
        tracks = station.get('tracks', [])
        old_index = self.selected_track_index
        new_index = max(0, min(len(tracks) - 1, old_index + delta))
        if new_index == old_index:
            return
        tracks.insert(new_index, tracks.pop(old_index))
        self.selected_track_index = new_index
        self.mark_dirty()
        self.refresh_all()

    def sync_selected_track_length(self) -> None:
        track = self._current_track()
        if not track or not self.scan_result:
            return
        rel = normalize_path(track.get('filename', ''))
        info = self.scan_result.audio_files.get(rel.lower())
        if not info:
            messagebox.showinfo('Трек', 'Файл трека не найден в текущем скане.')
            return
        track['length'] = str(info.duration_ms)
        self.mark_dirty()
        self.refresh_all()

    def pick_track_file_for_selected_track(self) -> None:
        track = self._current_track()
        if not track:
            return
        initialdir = str(Path(self.scan_result.radio_dir)) if self.scan_result else str(self.workspace_root)
        path = filedialog.askopenfilename(
            title='Выбери аудиофайл',
            initialdir=initialdir,
            filetypes=[('Audio', '*.mp3 *.wav *.ogg *.flac *.m4a *.aac *.wma'), ('All files', '*.*')],
        )
        if not path:
            return
        resolved = Path(path)
        rel = None
        if self.scan_result:
            try:
                rel = normalize_path(resolved.relative_to(Path(self.scan_result.radio_dir)).as_posix())
            except Exception:
                rel = None
        track['filename'] = rel or str(resolved)
        if self.scan_result:
            info = self.scan_result.audio_files.get(normalize_path(track['filename']).lower())
            if info:
                track['length'] = str(info.duration_ms)
        self.track_filename_var.set(track['filename'])
        self.track_length_var.set(track['length'])
        self.mark_dirty()
        self.refresh_all()

    def apply_track_edits(self) -> None:
        if self.suspend_var_events:
            return
        track = self._current_track()
        if not track:
            return
        new_name = self.track_name_var.get().strip()
        new_filename = normalize_path(self.track_filename_var.get())
        new_volume = self.track_volume_var.get().strip() or '1.0'
        new_length = self.track_length_var.get().strip() or '0'
        if (
            track.get('name') != new_name
            or track.get('filename') != new_filename
            or track.get('volume') != new_volume
            or track.get('length') != new_length
        ):
            track['name'] = new_name
            track['filename'] = new_filename
            track['volume'] = new_volume
            track['length'] = new_length
            self.mark_dirty()
            self.refresh_all()

    # ------------------------------------------------------------------
    # Selection / drag and drop
    # ------------------------------------------------------------------
    def on_station_selected(self, _event: Any) -> None:
        selection = self.station_tree.selection()
        if not selection:
            return
        self.selected_station_uid = selection[0]
        self.selected_track_index = None
        self.refresh_station_detail()
        self.refresh_track_tree()
        self.refresh_track_detail()

    def on_track_selected(self, _event: Any) -> None:
        selection = self.track_tree.selection()
        if not selection:
            self.selected_track_index = None
            self.refresh_track_detail()
            return
        self.selected_track_index = int(selection[0])
        self.refresh_track_detail()

    def on_station_drag_start(self, event: Any) -> None:
        row = self.station_tree.identify_row(event.y)
        self._drag_station_uid = row or None
        if row:
            self.station_tree.selection_set(row)
            self.selected_station_uid = row

    def on_station_drag_motion(self, event: Any) -> None:
        if not self._drag_station_uid:
            return
        row = self.station_tree.identify_row(event.y)
        if not row or row == self._drag_station_uid:
            return
        moving = next((rec for rec in self.station_records if rec['uid'] == self._drag_station_uid), None)
        target = next((rec for rec in self.station_records if rec['uid'] == row), None)
        if moving is None or target is None:
            return
        old_index = self.station_records.index(moving)
        new_index = self.station_records.index(target)
        if old_index == new_index:
            return
        self.station_records.insert(new_index, self.station_records.pop(old_index))
        self._drag_station_uid = moving['uid']
        self.selected_station_uid = moving['uid']
        self.mark_dirty()
        self.refresh_station_list()

    def on_station_drag_end(self, _event: Any) -> None:
        self._drag_station_uid = None

    def on_track_drag_start(self, event: Any) -> None:
        row = self.track_tree.identify_row(event.y)
        self._drag_track_index = int(row) if row else None
        if row:
            self.track_tree.selection_set(row)
            self.selected_track_index = int(row)

    def on_track_drag_motion(self, event: Any) -> None:
        if self._drag_track_index is None:
            return
        row = self.track_tree.identify_row(event.y)
        if not row:
            return
        target_index = int(row)
        if target_index == self._drag_track_index:
            return
        station = self._current_station()
        if not station:
            return
        tracks = station.get('tracks', [])
        if self._drag_track_index < 0 or self._drag_track_index >= len(tracks):
            return
        tracks.insert(target_index, tracks.pop(self._drag_track_index))
        self._drag_track_index = target_index
        self.selected_track_index = target_index
        self.mark_dirty()
        self.refresh_track_tree()

    def on_track_drag_end(self, _event: Any) -> None:
        self._drag_track_index = None

    # ------------------------------------------------------------------
    # Refresh
    # ------------------------------------------------------------------
    def _passes_station_filter(self, record: Dict[str, Any]) -> bool:
        mode = self.station_filter_var.get()
        if mode == 'В radio.dat' and not record.get('enabled'):
            return False
        if mode == 'Не в radio.dat' and record.get('enabled'):
            return False
        if mode == 'Проблемные' and self._record_missing_tracks(record) == 0 and self._record_folder(record) and self._station_has_icon(record):
            return False
        if mode == 'Без иконки' and self._station_has_icon(record):
            return False
        search = self.search_var.get().strip().lower()
        if search:
            text = ' '.join(
                [
                    str(record['station'].get('displayName', '')),
                    str(record['station'].get('name', '')),
                    str(record.get('folder_key', '')),
                    str(record['station'].get('icon', '')),
                ]
            ).lower()
            if search not in text:
                return False
        return True

    def refresh_all(self) -> None:
        self.refresh_cards()
        self.refresh_station_list()
        self.refresh_station_detail()
        self.refresh_track_tree()
        self.refresh_track_detail()
        self.refresh_summary()

    def refresh_cards(self) -> None:
        enabled = sum(1 for record in self.station_records if record.get('enabled'))
        disabled = sum(1 for record in self.station_records if not record.get('enabled'))
        missing = sum(1 for record in self.station_records if self._record_missing_tracks(record) > 0)
        no_icons = sum(1 for record in self.station_records if not self._station_has_icon(record))
        self.card_enabled_var.set(str(enabled))
        self.card_disabled_var.set(str(disabled))
        self.card_missing_var.set(str(missing))
        self.card_icons_var.set(str(no_icons))

    def refresh_station_list(self) -> None:
        children = self.station_tree.get_children()
        if children:
            self.station_tree.delete(*children)
        visible = [record for record in self.station_records if self._passes_station_filter(record)]
        for record in visible:
            folder = self._record_folder(record)
            display = record['station'].get('displayName') or record['station'].get('name') or '(без имени)'
            tech_name = record['station'].get('name', '')
            folder_name = folder.folder_name if folder else ''
            track_count = len(record['station'].get('tracks', []))
            state = self._record_state_text(record)
            dat_mark = 'ВКЛ' if record.get('enabled') else 'ВЫКЛ'
            missing = self._record_missing_tracks(record)
            tag = 'enabled' if record.get('enabled') else 'disabled'
            if missing:
                tag = 'missing'
            elif not folder or not self._station_has_icon(record):
                tag = 'problem'
            image = self._icon_for_record(record, LIST_ICON_SIZE)
            self.station_tree.insert(
                '',
                'end',
                iid=record['uid'],
                text=display,
                image=image,
                values=(dat_mark, tech_name, folder_name, track_count, state),
                tags=(tag,),
            )
        if visible:
            if self.selected_station_uid not in {record['uid'] for record in visible}:
                self.selected_station_uid = visible[0]['uid']
            self.station_tree.selection_set(self.selected_station_uid)
            self.station_tree.focus(self.selected_station_uid)
            self.station_tree.see(self.selected_station_uid)
        else:
            self.selected_station_uid = None

    def refresh_station_detail(self) -> None:
        record = self._current_record()
        self.suspend_var_events = True
        try:
            if not record:
                self.station_enabled_var.set(False)
                self.station_state_var.set('')
                self.station_name_var.set('')
                self.station_display_var.set('')
                self.station_icon_var.set('')
                self.station_folder_hint_var.set('')
                self.station_problem_var.set('')
                self.icon_preview_label.configure(text='Нет станции', image='')
                return
            station = record['station']
            folder = self._record_folder(record)
            self.station_enabled_var.set(bool(record.get('enabled')))
            self.station_state_var.set(self._record_state_text(record))
            self.station_name_var.set(station.get('name', ''))
            self.station_display_var.set(station.get('displayName', ''))
            self.station_icon_var.set(station.get('icon', ''))
            hint = []
            if folder:
                hint.append(f'Папка: {folder.folder_name}')
                hint.append(f'треков на диске: {len(folder.tracks)}')
                hint.append(f'иконок/картинок: {len(folder.image_files)}')
            else:
                hint.append('Папка на диске не найдена')
            self.station_folder_hint_var.set(' | '.join(hint))
            self.station_problem_var.set(self._record_problem_text(record))
            image = self._icon_for_record(record, PREVIEW_ICON_SIZE)
            self.icon_preview_label.configure(image=image, text='')
            self.icon_preview_label.image = image
        finally:
            self.suspend_var_events = False

    def refresh_track_tree(self) -> None:
        children = self.track_tree.get_children()
        if children:
            self.track_tree.delete(*children)
        station = self._current_station()
        if not station:
            return
        tracks = station.get('tracks', [])
        for index, track in enumerate(tracks):
            rel = normalize_path(track.get('filename', ''))
            exists = bool(self.scan_result and rel.lower() in self.scan_result.audio_files) if rel else False
            status = 'OK' if exists else ('нет файла' if rel else 'пусто')
            self.track_tree.insert(
                '',
                'end',
                iid=str(index),
                values=(
                    track.get('name', ''),
                    track.get('filename', ''),
                    track.get('volume', ''),
                    track.get('length', ''),
                    status,
                ),
            )
        if tracks:
            if self.selected_track_index is None or self.selected_track_index >= len(tracks):
                self.selected_track_index = 0
            iid = str(self.selected_track_index)
            self.track_tree.selection_set(iid)
            self.track_tree.focus(iid)
            self.track_tree.see(iid)
        else:
            self.selected_track_index = None

    def refresh_track_detail(self) -> None:
        track = self._current_track()
        self.suspend_var_events = True
        try:
            if not track:
                self.track_name_var.set('')
                self.track_filename_var.set('')
                self.track_volume_var.set('')
                self.track_length_var.set('')
                self.track_status_var.set('')
                return
            self.track_name_var.set(track.get('name', ''))
            self.track_filename_var.set(track.get('filename', ''))
            self.track_volume_var.set(track.get('volume', ''))
            self.track_length_var.set(track.get('length', ''))
            rel = normalize_path(track.get('filename', ''))
            if self.scan_result and rel.lower() in self.scan_result.audio_files:
                self.track_status_var.set('Файл найден в скане.')
            elif rel:
                self.track_status_var.set('Файл не найден в текущем скане.')
            else:
                self.track_status_var.set('Путь к файлу пока не задан.')
        finally:
            self.suspend_var_events = False

    def refresh_summary(self) -> None:
        enabled = sum(1 for record in self.station_records if record.get('enabled'))
        disabled = sum(1 for record in self.station_records if not record.get('enabled'))
        tracks = sum(len(record['station'].get('tracks', [])) for record in self.station_records)
        missing = sum(self._record_missing_tracks(record) for record in self.station_records)
        dirty = 'есть несохранённые изменения' if self.dirty else 'всё сохранено'
        self.summary_var.set(
            f'Станций: {len(self.station_records)} | В radio.dat: {enabled} | Не в radio.dat: {disabled} | Треков: {tracks} | Отсутствующих файлов: {missing} | {dirty}'
        )


def main() -> None:
    app = RadioEditorApp()
    app.mainloop()


if __name__ == '__main__':
    main()
