#!/usr/bin/env python3
"""ZCMU 成绩监控器"""
import json, time, re, base64, threading, smtplib, sys
from datetime import datetime
from email.mime.text import MIMEText
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
import requests

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).parent
else:
    BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "config.json"
STATE_FILE = BASE_DIR / "state.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
CAS_SERVICE = (
    "https://xjyt.zcmu.edu.cn:443/cas/login/cas/login?rzxx=supwisdom"
    "&service=http://jwmk.zcmu.edu.cn/jwglxt/xtgl/index_initMenu.html"
)


class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("ZCMU 成绩监控器")
        self.root.geometry("660x800")
        self.root.minsize(560, 480)
        self.root.configure(bg="#f0f2f5")
        self.session = None; self.timer_id = None; self.busy = False; self._tick_id = None
        self.xnm_list = [("2025-2026", "2025")]
        self.xqm_list = [("2", "12")]
        self._init_icon()
        self.load_config()
        self.setup_ui()
        if STATE_FILE.exists():
            self._load_history()

    def load_config(self):
        if CONFIG_FILE.exists():
            self.cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        else:
            self.cfg = {}
            CONFIG_FILE.write_text(json.dumps({
                "login_mode": "cookie", "cookie": "",
                "student_id": "", "password": "",
                "smtp_user": "", "smtp_pass": "", "mail_to": ""
            }, ensure_ascii=False, indent=2), encoding="utf-8")

    def save_config(self):
        CONFIG_FILE.write_text(json.dumps({
            "login_mode": self.login_mode.get(), "cookie": self.cookie_v.get(),
            "student_id": self.sid_v.get(), "password": self.pwd_v.get(),
            "smtp_user": self.smtp_u.get(), "smtp_pass": self.smtp_p.get(),
            "mail_to": self.mail_v.get()
        }, ensure_ascii=False, indent=2), encoding="utf-8")

    def log(self, msg):
        self.root.after(0, lambda m=msg: self.log_box.insert("end", m + "\n") or self.log_box.see("end"))

    def set_busy(self, v):
        self.busy = v; s = "disabled" if v else "normal"
        self.connect_btn["state"] = s; self.query_btn["state"] = s

    # ── 学期 ──
    def _fetch_semesters(self):
        if not self.session: return
        try:
            from bs4 import BeautifulSoup
            jw = self.cfg.get("jw_url", "http://jwmk.zcmu.edu.cn").rstrip("/")
            r = self.session.get(
                f"{jw}/jwglxt/cjcx/cjcx_cxDgXscj.html?gnmkdm=N305005&layout=default", timeout=15)
            r.encoding = "utf-8"
            soup = BeautifulSoup(r.text, "html.parser")
            xn, xq = [], []
            for o in soup.select("select#xnm option"):
                v, t = o.get("value", ""), o.get_text(strip=True)
                if v: xn.append((t, v))
            for o in soup.select("select#xqm option"):
                v, t = o.get("value", ""), o.get_text(strip=True)
                if v: xq.append((t, v))
            if not xn:
                self.log("[学期] 未找到选项")
                return
            self.xnm_list, self.xqm_list = xn, xq
            self.root.after(0, lambda: self._apply_semesters(xn, xq))
        except Exception as e:
            self.log(f"[学期] 获取失败: {e}")

    def _apply_semesters(self, xn, xq):
        self.xnm_cb["values"] = [t for t, _ in xn]
        self.xqm_cb["values"] = [t for t, _ in xq]
        cur_xn = self.xnm_v.get()
        cur_xq = self.xqm_v.get()
        if cur_xn not in [t for t, _ in xn]:
            tgt = next((t for t, v in xn if v == "2025"), xn[0][0])
            self.xnm_v.set(tgt)
        if cur_xq not in [t for t, _ in xq]:
            self.xqm_v.set(next((t for t, v in xq if v == "12"), xq[0][0] if xq else ""))
        self.log("[学期] 已加载")

    def _verify_session(self, s):
        jw = self.cfg.get("jw_url", "http://jwmk.zcmu.edu.cn").rstrip("/")
        try:
            r = s.post(jw + "/jwglxt/xtgl/index_cxWdyy.html?localeKey=zh_CN&gnmkdm=index",
                       headers={"X-Requested-With": "XMLHttpRequest"}, timeout=10, allow_redirects=False)
            return r.status_code == 200
        except Exception:
            return False

    def _login(self, s):
        if self.login_mode.get() == "cookie":
            c = self.cookie_v.get().strip()
            if not c:
                self.log("[错误] Cookie 为空")
                return False
            s.headers["Cookie"] = c
            ok = self._verify_session(s)
            self.log("[连接] Cookie " + ("有效" if ok else "无效"))
            return ok
        else:
            sid = self.sid_v.get().strip()
            pwd = self.pwd_v.get()
            if not sid or not pwd:
                self.log("[错误] 学号或密码为空")
                return False
            try:
                return self._cas_login(s, sid, pwd)
            except Exception as e:
                self.log(f"[错误] 登录异常: {e}")
                return False

    # ── 连接 ──
    def do_connect(self):
        if self.busy: return
        self.set_busy(True)
        self.log("[连接] 正在连接...")

        def run():
            s = requests.Session(); s.headers["User-Agent"] = UA
            ok = self._login(s)
            if ok:
                self.session = s; self._fetch_semesters()
                self.root.after(0, lambda: self.status_lbl.configure(text="\u2713 已连接", fg="#059669"))
            else:
                self.session = None
                self.root.after(0, lambda: self.status_lbl.configure(text="\u2717 未连接", fg="#dc2626"))
            self.root.after(0, lambda: self.set_busy(False))
        threading.Thread(target=run, daemon=True).start()

    def _cas_login(self, s, sid, pwd):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.hazmat.backends import default_backend
        import urllib.parse

        cas_url = "https://cas.paas.zcmu.edu.cn/cas/login?service=" + urllib.parse.quote(CAS_SERVICE, safe="")
        r = s.get(cas_url, timeout=30)
        m = re.search(r'name="execution" value="([^"]+)"', r.text)
        if not m: self.log("[错误] 未找到 execution token"); return False
        pk = s.get("https://cas.paas.zcmu.edu.cn/cas/jwt/publicKey", timeout=10)
        pub = serialization.load_pem_public_key(pk.text.encode(), backend=default_backend())
        enc = pub.encrypt(pwd.encode("utf-8"), padding.PKCS1v15())
        s.post(cas_url, data={
            "username": sid, "password": "__RSA__" + base64.b64encode(enc).decode(),
            "captcha": "", "currentMenu": "1", "failN": "0",
            "execution": m.group(1), "_eventId": "submit", "geolocation": "",
        }, allow_redirects=True, timeout=30)
        jw = self.cfg.get("jw_url", "http://jwmk.zcmu.edu.cn").rstrip("/")
        try:
            r = s.post(jw + "/jwglxt/xtgl/index_cxWdyy.html?localeKey=zh_CN&gnmkdm=index",
                       headers={"X-Requested-With": "XMLHttpRequest"}, timeout=10, allow_redirects=False)
            ok = r.status_code == 200
        except Exception:
            ok = False
        self.log("[登录] " + ("成功" if ok else "失败"))
        return ok

    # ── 查询 ──
    def do_query(self, notify=False):
        if self.busy: return
        if not self.session:
            messagebox.showwarning("提示", "请先点击「连接」登录教务系统")
            return
        self.set_busy(True)

        def run():
            jw = self.cfg.get("jw_url", "http://jwmk.zcmu.edu.cn").rstrip("/")
            xn = dict(self.xnm_list).get(self.xnm_v.get(), "2025")
            xq = dict(self.xqm_list).get(self.xqm_v.get(), "12")

            def _query():
                return self.session.post(
                    f"{jw}/jwglxt/cjcx/cjcx_cxXsgrcj.html?doType=query&gnmkdm=N305005",
                    data=(f"xnm={xn}&xqm={xq}&sfzgcj=&kcbj=&pkey=&_search=false"
                          f"&nd={int(time.time() * 1000)}&queryModel.showCount=100"
                          f"&queryModel.currentPage=1&queryModel.sortName=+"
                          f"&queryModel.sortOrder=asc&time=0"),
                    headers={
                        "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
                        "X-Requested-With": "XMLHttpRequest",
                        "Accept": "application/json, text/javascript, */*; q=0.01",
                        "Referer": f"{jw}/jwglxt/cjcx/cjcx_cxDgXscj.html?gnmkdm=N305005&layout=default",
                    }, timeout=15, allow_redirects=False)

            try:
                items = _query().json().get("items", [])
            except Exception as e:
                self.log(f"[查询] 失败: {e}")
                if self.login_mode.get() == "cookie":
                    self.log("[查询] Cookie 可能已过期，请重新从浏览器获取")
                    self.root.after(0, lambda: self.set_busy(False)); return
                self.log("[查询] 尝试重新登录...")
                s = requests.Session(); s.headers["User-Agent"] = UA
                if not self._login(s):
                    self.log("[查询] 重新登录失败")
                    self.root.after(0, lambda: self.set_busy(False)); return
                self.session = s
                self._fetch_semesters()
                self.root.after(0, lambda: self.status_lbl.configure(text="\u2713 已连接", fg="#059669"))
                try:
                    items = _query().json().get("items", [])
                except Exception as e2:
                    self.log(f"[查询] 重试失败: {e2}")
                    self.root.after(0, lambda: self.set_busy(False)); return

            clean = [{k: item.get(k, "") for k in ["kcmc", "cj", "xf", "jd", "ksxz"]}
                     for item in items]
            self.log(f"[查询] {len(clean)} 条")
            self.root.after(0, lambda: self._show_scores(clean))

            changed = False
            if STATE_FILE.exists():
                st = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                old_keys = {"|".join(s.get(k, "") for k in ["kcmc", "ksxz"]): s
                            for s in st.get("scores", [])}
                new_keys = {"|".join(s.get(k, "") for k in ["kcmc", "ksxz"]): s
                            for s in clean}
                new_courses = [(k, new_keys[k]) for k in new_keys if k not in old_keys]
                if new_courses:
                    changed = True
                    names = [c[1]["kcmc"] for c in new_courses]
                    self.log(f"[变动] +{len(new_courses)} 门: {', '.join(names)}")
                    if notify:
                        self._send_mail(new_courses)
                    self.root.after(0, lambda: messagebox.showinfo(
                        "成绩更新", f"新增 {len(new_courses)} 门成绩！\n\n" + "\n".join(names)))
                else:
                    self.log("[对比] 无变化")
            else:
                self.log("[基线] 首次建立")

            try:
                STATE_FILE.write_text(json.dumps(
                    {"scores": clean, "last_check": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
                    ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception as e:
                self.log(f"[存储] 写入失败: {e}")
            self.root.after(0, lambda: self.set_busy(False))

        threading.Thread(target=run, daemon=True).start()

    def _show_scores(self, clean):
        for row in self.tree.get_children():
            self.tree.delete(row)
        for s in clean:
            self.tree.insert("", "end", values=(
                s.get("kcmc", ""), s.get("cj", ""), s.get("jd", ""),
                s.get("xf", ""), s.get("ksxz", "")))

    def _load_history(self):
        try:
            st = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            scores = st.get("scores", [])
            if scores:
                self._show_scores(scores)
                self.log(f"[历史] 已加载 {len(scores)} 条记录")
        except Exception:
            pass

    # ── 邮件 ──
    def _send_mail(self, new_courses):
        u = self.smtp_u.get().strip()
        if not u or not self.mail_v.get().strip():
            return
        rows = ""
        for _, c in new_courses:
            rows += f"<tr><td>{c.get('kcmc', '')}</td><td>{c.get('cj', '')}</td></tr>"
        html = (
            '<html><body style="font-family:sans-serif">'
            '<table border="1" cellpadding="8" cellspacing="0"'
            ' style="border-collapse:collapse;width:300px">'
            '<tr style="background:#f0f0f0"><th>课程</th><th>成绩</th></tr>'
            + rows +
            '</table>'
            '<p style="color:#999;margin-top:16px">下学期继续努力哦~</p>'
            '</body></html>'
        )
        try:
            srv = smtplib.SMTP(self.cfg.get("smtp_server", "smtp.qq.com"),
                               int(self.cfg.get("smtp_port", 587)), timeout=20)
            srv.ehlo(); srv.starttls(); srv.ehlo()
            srv.login(u, self.smtp_p.get())
            msg = MIMEText(html, "html", "utf-8")
            msg["Subject"] = "期末成绩更新啦！！！"
            msg["From"] = u; msg["To"] = self.mail_v.get().strip()
            srv.sendmail(u, self.mail_v.get().strip(), msg.as_string())
            srv.quit()
            self.log("[邮件] 已发送")
        except Exception as e:
            self.log(f"[邮件] 失败: {e}")

    # ── 定时 ──
    def toggle_timer(self):
        if self.timer_id:
            self.root.after_cancel(self.timer_id); self.timer_id = None
            self._tick_id and self.root.after_cancel(self._tick_id)
            self.timer_btn.configure(text="\u25b6 启动", bg="#059669", fg="#fff")
            self.countdown_lbl.configure(text="")
            self.log("[定时] 已停止"); return
        try:
            mins = int(self.timer_min.get())
            if mins < 15: raise ValueError
        except Exception:
            messagebox.showwarning("错误", "请输入不小于 15 的分钟数"); return
        self.timer_count = 0; self.timer_mins = mins; self._tick_id = None
        self.timer_remaining = mins * 60
        self.log(f"[定时] 每 {mins} 分钟"); self.timer_btn.configure(text="\u25a0 停止", bg="#dc2626", fg="#fff")
        self.timer_id = True; self._tick()

    def _tick(self):
        if not self.timer_id: return
        m, s = divmod(self.timer_remaining, 60)
        self.countdown_lbl.configure(text=f"  {m}:{s:02d}")
        if self.timer_remaining <= 0:
            if not self.busy:
                self.timer_count += 1
                self.log(f"[定时] 第 {self.timer_count} 次查询")
                self.do_query(notify=True)
                self.timer_remaining = self.timer_mins * 60
        else:
            self.timer_remaining -= 1
        self._tick_id = self.root.after(1000, self._tick)

    # ── UI ──
    def _init_icon(self):
        if getattr(sys, "frozen", False):
            self.root.iconbitmap(sys.executable)
        else:
            ico = BASE_DIR / "icon.ico"
            if ico.exists():
                self.root.iconbitmap(str(ico))

    def setup_ui(self):
        style = ttk.Style(); style.theme_use("clam")
        style.configure("Treeview", background="#fff", foreground="#333",
                        fieldbackground="#fff", rowheight=26)
        style.configure("Treeview.Heading", background="#e8ecf1",
                        foreground="#555", font="TkHeadingFont")
        style.map("Treeview", background=[("selected", "#dbeafe")],
                  foreground=[("selected", "#1e40af")])

        bg = "#f0f2f5"

        def btn(parent, text, cmd, accent=True, small=False):
            bc = "#1e40af" if accent else "#64748b"
            hv = "#1e3a8a" if accent else "#475569"
            b = tk.Button(parent, text=text, command=cmd, bg=bc, fg="white",
                          relief="flat", padx=10 if small else 14,
                          pady=1 if small else 4,
                          activebackground=hv, activeforeground="white", cursor="hand2")
            b.bind("<Enter>", lambda e, bb=b, h=hv: bb.configure(bg=h))
            b.bind("<Leave>", lambda e, bb=b, c=bc: bb.configure(bg=c))
            return b

        def entry(parent, var, w=None, show=None):
            e = tk.Entry(parent, textvariable=var, bg="#f8fafc", fg="#1e293b",
                         relief="solid", bd=1, insertbackground="#1e40af")
            if w: e.configure(width=w)
            if show: e.configure(show=show)
            e.bind("<FocusIn>", lambda ev, ee=e: ee.configure(bg="#fff"))
            e.bind("<FocusOut>", lambda ev, ee=e: ee.configure(bg="#f8fafc"))
            return e

        # ── 顶部 ──
        top = tk.Frame(self.root, bg="white", highlightbackground="#e2e8f0",
                       highlightthickness=1, padx=14, pady=8)
        top.pack(fill="x", padx=10, pady=(8, 0))
        tk.Label(top, text="ZCMU 成绩监控器", bg="white", fg="#1e293b",
                 font="TkHeadingFont").pack(side="left")
        self.status_lbl = tk.Label(top, text="  未连接", bg="white", fg="#94a3b8")
        self.status_lbl.pack(side="right", padx=(0, 8))
        btn(top, "打开教务网站", lambda: __import__("webbrowser").open(
            "http://jwmk.zcmu.edu.cn/jwglxt/cjcx/cjcx_cxDgXscj.html?gnmkdm=N305005&layout=default"
        ), accent=False, small=True).pack(side="right")

        # ── 登录卡片 ──
        f1 = tk.Frame(self.root, bg="white", highlightbackground="#e2e8f0",
                      highlightthickness=1, padx=14, pady=10)
        f1.pack(fill="x", padx=10, pady=6)

        hdr = tk.Frame(f1, bg="white"); hdr.pack(fill="x", pady=(0, 6))
        tk.Label(hdr, text="连接教务系统", bg="white", fg="#334155",
                 font="TkHeadingFont").pack(side="left")

        self.login_mode = tk.StringVar(value=self.cfg.get("login_mode", "cookie"))
        bar = tk.Frame(f1, bg="white"); bar.pack(fill="x")
        tk.Radiobutton(bar, text="Cookie", variable=self.login_mode, value="cookie",
                       bg="white", fg="#334155", selectcolor="white",
                       activebackground="white", activeforeground="#1e40af",
                       command=self._toggle_mode).pack(side="left", padx=(0, 12))
        tk.Radiobutton(bar, text="密码登录", variable=self.login_mode, value="password",
                       bg="white", fg="#334155", selectcolor="white",
                       activebackground="white", activeforeground="#1e40af",
                       command=self._toggle_mode).pack(side="left")

        self.cookie_panel = tk.Frame(f1, bg="white")
        self.cookie_v = tk.StringVar(value=self.cfg.get("cookie", ""))
        entry(self.cookie_panel, self.cookie_v).pack(fill="x", pady=2)

        self.pwd_panel = tk.Frame(f1, bg="white")
        pr = tk.Frame(self.pwd_panel, bg="white"); pr.pack(fill="x")
        tk.Label(pr, text="学号", bg="white", fg="#64748b").pack(side="left")
        self.sid_v = tk.StringVar(value=self.cfg.get("student_id", ""))
        entry(pr, self.sid_v, 16).pack(side="left", padx=6)
        tk.Label(pr, text="密码", bg="white", fg="#64748b").pack(side="left")
        self.pwd_v = tk.StringVar(value=self.cfg.get("password", ""))
        entry(pr, self.pwd_v, 16, "*").pack(side="left")

        # 操作行
        act = tk.Frame(f1, bg="white"); act.pack(fill="x", pady=(8, 0))
        self.connect_btn = btn(act, "连接", self.do_connect)
        self.connect_btn.pack(side="left", padx=(0, 12))
        self.xnm_v = tk.StringVar(value=self.xnm_list[0][0])
        self.xnm_cb = ttk.Combobox(act, textvariable=self.xnm_v,
                                    values=[t for t, _ in self.xnm_list],
                                    state="readonly", width=12)
        self.xnm_cb.pack(side="left", padx=(0, 4))
        self.xqm_v = tk.StringVar(value=self.xqm_list[0][0])
        self.xqm_cb = ttk.Combobox(act, textvariable=self.xqm_v,
                                    values=[t for t, _ in self.xqm_list],
                                    state="readonly", width=6)
        self.xqm_cb.pack(side="left", padx=(0, 12))
        self.query_btn = btn(act, "查询成绩", self.do_query)
        self.query_btn.pack(side="left")

        tk.Label(act, text="   定时", bg="white", fg="#64748b").pack(side="left")
        self.timer_min = tk.StringVar(value="60")
        tk.Entry(act, textvariable=self.timer_min, width=4, bg="#f8fafc",
                 fg="#1e293b", relief="solid", bd=1, justify="center",
                 insertbackground="#1e40af").pack(side="left", padx=4)
        tk.Label(act, text="分钟", bg="white", fg="#94a3b8").pack(side="left", padx=(0, 6))
        self.timer_btn = btn(act, "\u25b6 启动", self.toggle_timer, accent=False, small=True)
        self.timer_btn.pack(side="left", padx=(0, 6))
        self.countdown_lbl = tk.Label(act, text="", bg="white", fg="#94a3b8")
        self.countdown_lbl.pack(side="left")

        self._toggle_mode()

        # ── 成绩表格 ──
        f2 = tk.Frame(self.root, bg="white", highlightbackground="#e2e8f0",
                      highlightthickness=1, padx=10, pady=8)
        f2.pack(fill="both", expand=True, padx=10, pady=6)
        tk.Label(f2, text="成绩列表", bg="white", fg="#334155",
                 font="TkHeadingFont").pack(anchor="w", pady=(0, 4))

        cols = ("课程", "成绩", "绩点", "学分", "考试")
        self.tree = ttk.Treeview(f2, columns=cols, show="headings", height=6)
        for c, w in zip(cols, [230, 60, 60, 60, 90]):
            self.tree.heading(c, text=c); self.tree.column(c, width=w, anchor="center")
        self.tree.column("课程", anchor="w")
        self.tree.pack(fill="both", expand=True)

        # ── 邮件通知（可选项） ──
        mail = tk.Frame(self.root, bg="white", highlightbackground="#e2e8f0",
                        highlightthickness=1, padx=10, pady=6)
        mail.pack(fill="x", padx=10, pady=(0, 6))
        tk.Label(mail, text="邮件通知（可选项）", bg="white", fg="#94a3b8").pack(anchor="w", pady=(0, 2))
        mr = tk.Frame(mail, bg="white"); mr.pack(fill="x")
        tk.Label(mr, text="发件邮箱", bg="white", fg="#64748b").pack(side="left")
        self.smtp_u = tk.StringVar(value=self.cfg.get("smtp_user", ""))
        entry(mr, self.smtp_u, 18).pack(side="left", padx=4)
        tk.Label(mr, text="授权码", bg="white", fg="#64748b").pack(side="left")
        self.smtp_p = tk.StringVar(value=self.cfg.get("smtp_pass", ""))
        entry(mr, self.smtp_p, 16, "*").pack(side="left", padx=4)
        tk.Label(mr, text="收件邮箱", bg="white", fg="#64748b").pack(side="left")
        self.mail_v = tk.StringVar(value=self.cfg.get("mail_to", ""))
        entry(mr, self.mail_v, 16).pack(side="left", padx=4)

        # ── 底部：日志 ──
        f3 = tk.Frame(self.root, bg="white", highlightbackground="#e2e8f0",
                      highlightthickness=1, padx=10, pady=6)
        f3.pack(fill="x", padx=10, pady=(0, 8))
        tk.Label(f3, text="运行日志", bg="white", fg="#334155",
                 font="TkHeadingFont").pack(anchor="w", pady=(0, 3))
        self.log_box = tk.Text(f3, height=6, bg="#f8fafc", fg="#475569",
                               relief="solid", bd=1, padx=6, pady=4, wrap="word")
        self.log_box.pack(fill="both", expand=True)

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.log("[就绪] 选择登录方式，点击「连接」")

    def _toggle_mode(self):
        if self.login_mode.get() == "cookie":
            self.pwd_panel.pack_forget(); self.cookie_panel.pack(fill="x", pady=2)
        else:
            self.cookie_panel.pack_forget(); self.pwd_panel.pack(fill="x", pady=2)

    def on_close(self):
        if self.timer_id and self.timer_id is not True:
            self.root.after_cancel(self.timer_id)
        if hasattr(self, '_tick_id') and self._tick_id:
            self.root.after_cancel(self._tick_id)
        self.save_config(); self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    App().run()
