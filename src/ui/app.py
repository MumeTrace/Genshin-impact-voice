"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.3.0
@summary: 桌面图形界面主模块。
@description: 提供 Wiki URL 选择、中英日韩配音语言选择、角色名称搜索匹配、单个下载与批量全部下载功能。
@change: 2026-12-19 MumeTrace 新增配音语言下拉选择（zh/en/ja/ko）并透传至下载服务。
@change: 2026-12-19 MumeTrace 同步窗口版本标题至 v0.3.0 以适配 B站 BWIKI 完整接入。
"""

import threading
import tkinter as tk
from tkinter import messagebox, ttk

from src.core.models import SUPPORTED_LANGUAGES, CharacterEntry, WikiSite
from src.crawler.service import CrawlerService


class VoiceCrawlerApp:
    """
    原神 Wiki 语音爬虫 Tkinter 图形界面应用。

    @ivar root: Tkinter 根窗口。
    @type root: tk.Tk
    @ivar service: 爬虫业务服务实例。
    @type service: CrawlerService
    @ivar sites: 从配置文件读取的 Wiki 站点列表。
    @type sites: list[WikiSite]
    @ivar all_characters: 当前站点加载的全部角色列表。
    @type all_characters: list[CharacterEntry]
    @ivar filtered_characters: 搜索匹配后展示的角色列表。
    @type filtered_characters: list[CharacterEntry]
    """

    def __init__(self, root: tk.Tk, service: CrawlerService | None = None) -> None:
        """
        初始化界面布局与初始站点数据。

        @param root: Tkinter 根窗口。
        @type root: tk.Tk
        @param service: 可选的业务服务实例。
        @type service: CrawlerService | None
        """
        self.root = root
        self.root.title("原神 Wiki 语音爬虫 v0.3.0")
        self.root.geometry("760x560")
        self.root.minsize(640, 460)

        self.service = service or CrawlerService()
        self.sites: list[WikiSite] = []
        self.all_characters: list[CharacterEntry] = []
        self.filtered_characters: list[CharacterEntry] = []
        self._busy = False
        self._language_codes: list[str] = list(SUPPORTED_LANGUAGES.keys())
        self._language_labels: list[str] = list(SUPPORTED_LANGUAGES.values())

        self.site_var = tk.StringVar()
        self.url_var = tk.StringVar()
        self.language_var = tk.StringVar(value=self._language_labels[0])
        self.search_var = tk.StringVar()
        self.status_var = tk.StringVar(value="就绪")

        self._build_layout()
        self._load_sites()

    def _build_layout(self) -> None:
        """
        构建窗口控件布局。
        """
        main_frame = ttk.Frame(self.root, padding=12)
        main_frame.pack(fill=tk.BOTH, expand=True)

        # 站点与 URL 选择区
        site_frame = ttk.LabelFrame(main_frame, text="1. 选择 Wiki 站点 / URL", padding=10)
        site_frame.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(site_frame, text="站点:").grid(row=0, column=0, sticky=tk.W, padx=(0, 6))
        self.site_combo = ttk.Combobox(
            site_frame,
            textvariable=self.site_var,
            state="readonly",
            width=22,
        )
        self.site_combo.grid(row=0, column=1, sticky=tk.W, padx=(0, 12))
        self.site_combo.bind("<<ComboboxSelected>>", self._on_site_changed)

        ttk.Label(site_frame, text="URL:").grid(row=0, column=2, sticky=tk.W, padx=(0, 6))
        self.url_entry = ttk.Entry(site_frame, textvariable=self.url_var, state="readonly")
        self.url_entry.grid(row=0, column=3, sticky=tk.EW, padx=(0, 8))

        self.load_btn = ttk.Button(site_frame, text="加载角色列表", command=self._on_load_characters)
        self.load_btn.grid(row=0, column=4, sticky=tk.E)

        ttk.Label(site_frame, text="配音语言:").grid(row=1, column=0, sticky=tk.W, padx=(0, 6), pady=(8, 0))
        self.language_combo = ttk.Combobox(
            site_frame,
            textvariable=self.language_var,
            values=self._language_labels,
            state="readonly",
            width=22,
        )
        self.language_combo.grid(row=1, column=1, sticky=tk.W, padx=(0, 12), pady=(8, 0))
        self.language_combo.current(0)
        site_frame.columnconfigure(3, weight=1)

        # 搜索匹配区
        search_frame = ttk.LabelFrame(main_frame, text="2. 搜索匹配人物名字", padding=10)
        search_frame.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(search_frame, text="角色关键字:").pack(side=tk.LEFT, padx=(0, 6))
        self.search_entry = ttk.Entry(search_frame, textvariable=self.search_var)
        self.search_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        self.search_entry.bind("<Return>", lambda _event: self._on_search())
        self.search_entry.bind("<KeyRelease>", lambda _event: self._on_search())

        ttk.Button(search_frame, text="搜索", command=self._on_search).pack(side=tk.LEFT)

        # 角色列表与操作区
        list_frame = ttk.LabelFrame(main_frame, text="3. 匹配结果与下载", padding=10)
        list_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

        listbox_container = ttk.Frame(list_frame)
        listbox_container.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.character_listbox = tk.Listbox(listbox_container, selectmode=tk.SINGLE)
        scrollbar = ttk.Scrollbar(listbox_container, orient=tk.VERTICAL, command=self.character_listbox.yview)
        self.character_listbox.configure(yscrollcommand=scrollbar.set)
        self.character_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        action_frame = ttk.Frame(list_frame, padding=(12, 0, 0, 0))
        action_frame.pack(side=tk.RIGHT, fill=tk.Y)

        self.single_btn = ttk.Button(
            action_frame,
            text="下载选中人物",
            command=self._on_download_single,
            width=18,
        )
        self.single_btn.pack(fill=tk.X, pady=(0, 8))

        self.batch_btn = ttk.Button(
            action_frame,
            text="批量全部下载人物",
            command=self._on_download_all,
            width=18,
        )
        self.batch_btn.pack(fill=tk.X, pady=(0, 8))

        # 日志与进度区
        log_frame = ttk.LabelFrame(main_frame, text="运行日志", padding=8)
        log_frame.pack(fill=tk.BOTH, expand=False)

        self.log_text = tk.Text(log_frame, height=7, state=tk.DISABLED)
        self.log_text.pack(fill=tk.X, pady=(0, 6))

        self.progress = ttk.Progressbar(main_frame, mode="determinate")
        self.progress.pack(fill=tk.X, pady=(0, 4))

        ttk.Label(main_frame, textvariable=self.status_var).pack(anchor=tk.W)

    def _load_sites(self) -> None:
        """
        读取配置文件中的 Wiki 站点并填充下拉框。
        """
        try:
            self.sites = self.service.get_sites()
        except Exception as exc:
            self._append_log(f"读取站点配置失败: {exc}")
            messagebox.showerror("配置错误", f"无法读取站点配置:\n{exc}")
            return

        if not self.sites:
            self._append_log("未在 config/configuration.json 中找到有效站点 URL。")
            return

        names = [site.name for site in self.sites]
        self.site_combo["values"] = names
        self.site_combo.current(0)
        self._on_site_changed()
        self._append_log(f"已加载 {len(self.sites)} 个 Wiki 站点配置。")

    def _get_selected_site(self) -> WikiSite | None:
        """
        获取当前下拉框选中的站点对象。

        @return: 选中的 WikiSite，无有效选择时返回 None。
        @rtype: WikiSite | None
        """
        index = self.site_combo.current()
        if 0 <= index < len(self.sites):
            return self.sites[index]
        return None

    def _on_site_changed(self, _event: tk.Event | None = None) -> None:
        """
        切换站点时同步更新 URL 显示并清空旧角色列表。
        """
        site = self._get_selected_site()
        self.url_var.set(site.url if site else "")
        self.all_characters = []
        self._refresh_character_list([])

    def _on_load_characters(self) -> None:
        """
        后台线程加载当前站点的角色列表。
        """
        site = self._get_selected_site()
        if site is None:
            messagebox.showwarning("提示", "请先选择一个 Wiki 站点。")
            return
        if self._busy:
            return

        def worker() -> None:
            try:
                characters = self.service.list_characters(site)
                self.root.after(0, self._on_characters_loaded, characters, site.name)
            except Exception as exc:
                self.root.after(0, self._handle_task_error, "加载角色列表失败", exc)

        self._set_busy(True, f"正在加载 [{site.name}] 角色列表...")
        threading.Thread(target=worker, daemon=True).start()

    def _on_characters_loaded(self, characters: list[CharacterEntry], site_name: str) -> None:
        """
        主线程接收并渲染已加载的角色列表。
        """
        self.all_characters = characters
        self._on_search()
        self._append_log(f"站点 [{site_name}] 共加载 {len(characters)} 个角色。")
        self._set_busy(False, f"已加载 {len(characters)} 个角色")

    def _on_search(self) -> None:
        """
        根据搜索关键字过滤角色列表。
        """
        keyword = self.search_var.get()
        matched = self.service.search_characters(self.all_characters, keyword)
        self._refresh_character_list(matched)
        if self.all_characters:
            self.status_var.set(f"匹配到 {len(matched)} / {len(self.all_characters)} 个角色")

    def _refresh_character_list(self, entries: list[CharacterEntry]) -> None:
        """
        刷新列表框中的角色显示。
        """
        self.filtered_characters = entries
        self.character_listbox.delete(0, tk.END)
        for entry in entries:
            self.character_listbox.insert(tk.END, entry.name)

    def _get_selected_language(self) -> str:
        """
        获取当前下拉框选中的配音语言代码。

        @return: 语言代码（zh / en / ja / ko）。
        @rtype: str
        """
        index = self.language_combo.current()
        if 0 <= index < len(self._language_codes):
            return self._language_codes[index]
        return "zh"

    def _on_download_single(self) -> None:
        """
        下载当前列表中选中的单个角色语音。
        """
        selection = self.character_listbox.curselection()
        if not selection:
            messagebox.showinfo("提示", "请先在列表中选择一个人物。")
            return
        if self._busy:
            return

        entry = self.filtered_characters[selection[0]]
        language = self._get_selected_language()
        lang_label = SUPPORTED_LANGUAGES[language]

        def worker() -> None:
            try:
                items = self.service.download_character(entry, language=language)
                if items:
                    msg = f"角色 [{entry.name}]（{lang_label}）下载完成，共 {len(items)} 条语音。"
                    status = f"[{entry.name}] ({lang_label}) 下载完成"
                else:
                    msg = f"角色 [{entry.name}]（{lang_label}）暂无可下载语音。"
                    status = f"[{entry.name}] ({lang_label}) 暂无语音"
                self.root.after(
                    0,
                    lambda: (
                        self._append_log(msg),
                        self._set_busy(False, status),
                    ),
                )
            except Exception as exc:
                self.root.after(0, self._handle_task_error, f"下载 [{entry.name}] 失败", exc)

        self._set_busy(True, f"正在下载 [{entry.name}]（{lang_label}）...")
        threading.Thread(target=worker, daemon=True).start()

    def _on_download_all(self) -> None:
        """
        批量下载当前全部已加载角色的语音。
        """
        targets = list(self.all_characters)
        if not targets:
            messagebox.showinfo("提示", "当前没有可下载的角色列表，请先加载角色列表。")
            return
        if self._busy:
            return

        language = self._get_selected_language()
        lang_label = SUPPORTED_LANGUAGES[language]
        self.progress.configure(maximum=len(targets), value=0)

        def on_progress(current: int, total: int, message: str) -> None:
            self.root.after(
                0,
                lambda: (
                    self.progress.configure(value=current, maximum=total),
                    self.status_var.set(message),
                    self._append_log(message),
                ),
            )

        def worker() -> None:
            try:
                summary = self.service.download_all(
                    targets,
                    language=language,
                    on_progress=on_progress,
                )
                total_items = sum(summary.values())
                self.root.after(
                    0,
                    lambda: (
                        self._append_log(
                            f"批量下载完成（{lang_label}），共 {len(summary)} 个角色、{total_items} 条语音。"
                        ),
                        self._set_busy(False, f"批量下载完成（{lang_label}）"),
                    ),
                )
            except Exception as exc:
                self.root.after(0, self._handle_task_error, "批量下载失败", exc)

        self._set_busy(True, f"准备批量下载 {len(targets)} 个角色（{lang_label}）...")
        threading.Thread(target=worker, daemon=True).start()

    def _handle_task_error(self, title: str, exc: Exception) -> None:
        """
        统一处理后台任务异常并在界面提示。
        """
        self._append_log(f"{title}: {exc}")
        self._set_busy(False, title)
        messagebox.showerror(title, str(exc))

    def _set_busy(self, busy: bool, status: str) -> None:
        """
        切换操作按钮可用状态并更新状态栏文案。
        """
        self._busy = busy
        state = tk.DISABLED if busy else tk.NORMAL
        self.load_btn.configure(state=state)
        self.single_btn.configure(state=state)
        self.batch_btn.configure(state=state)
        self.status_var.set(status)

    def _append_log(self, message: str) -> None:
        """
        向界面日志框追加一行消息。
        """
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, f"{message}\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)


def launch_app() -> None:
    """
    创建根窗口并启动原神 Wiki 语音爬虫 GUI。
    """
    root = tk.Tk()
    VoiceCrawlerApp(root)
    root.mainloop()
