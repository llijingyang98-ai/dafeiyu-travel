using System;
using System.Drawing;
using System.IO;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

class TravelWindow : Form
{
    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr value);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr hWnd);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr hWnd, int cmdShow);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int processId);
    [DllImport("user32.dll")] static extern IntPtr SendMessage(IntPtr hWnd, int msg, IntPtr wParam, IntPtr lParam);
    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int value, int size);
    [DllImport("dwmapi.dll")] static extern int DwmFlush();
    [StructLayout(LayoutKind.Sequential)]
    struct NativeRect { public int Left, Top, Right, Bottom; }
    readonly WebView2 view = new WebView2();
    readonly Icon smallIcon;
    readonly Icon bigIcon;
    readonly ContextMenuStrip trayMenu = new ContextMenuStrip();
    readonly NotifyIcon trayIcon = new NotifyIcon();
    Size sentViewport;
    bool listening;
    bool closing;
    bool closeRequested;
    bool pageReady;
    bool pendingShow;
    bool shownTrayTip;
    FormWindowState lastExpandedState = FormWindowState.Normal;
    static int exitCode;
    static readonly string folder = AppDomain.CurrentDomain.BaseDirectory;
    readonly string cacheDirectory;
    readonly System.Windows.Forms.Timer startupTimer = new System.Windows.Forms.Timer { Interval = 20000 };

    [STAThread] static int Main(string[] args)
    {
        try { SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch (EntryPointNotFoundException) { }
        Console.SetIn(new StreamReader(Console.OpenStandardInput(), new UTF8Encoding(false)));
        Console.SetOut(new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush=true });
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        using (var window = new TravelWindow(args)) {
            const int WM_SETICON = 0x0080;
            const int DWMWA_TRANSITIONS_FORCEDISABLED = 3;
            int disableTransitions = 0;
            // Initialize the controller with a real HWND, taskbar icons, and native DWM transitions.
            IntPtr hwnd = window.Handle;
            if (window.smallIcon != null) SendMessage(hwnd, WM_SETICON, IntPtr.Zero, window.smallIcon.Handle);
            if (window.bigIcon != null) SendMessage(hwnd, WM_SETICON, (IntPtr)1, window.bigIcon.Handle);
            DwmSetWindowAttribute(hwnd, DWMWA_TRANSITIONS_FORCEDISABLED, ref disableTransitions, sizeof(int));
            window.BeginInvoke((Action)window.Start);
            Application.Run();
        }
        return exitCode;
    }

    static Icon LoadWindowIcon(string path, Size preferred)
    {
        if (!string.IsNullOrEmpty(path) && File.Exists(path)) {
            try { return new Icon(path, preferred); } catch { }
            try { return new Icon(path); } catch { }
        }
        try { return Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { return null; }
    }

    TravelWindow(string[] args)
    {
        Text = "大肥鱼行程规划";
        string iconPath = args.Length > 0 ? args[0] : "";
        smallIcon = LoadWindowIcon(iconPath, SystemInformation.SmallIconSize);
        bigIcon = LoadWindowIcon(iconPath, new Size(48, 48));
        if (bigIcon != null) Icon = bigIcon;
        string appDirectory = !string.IsNullOrEmpty(iconPath) ? Path.GetDirectoryName(Path.GetFullPath(iconPath)) : folder;
        cacheDirectory = Environment.GetEnvironmentVariable("TRAVEL_WEBVIEW_CACHE") ?? Path.Combine(appDirectory, "webview-cache");
        StartPosition = FormStartPosition.CenterScreen;
        var area = Screen.FromPoint(Cursor.Position).WorkingArea;
        float scale;
        using (var dc = Graphics.FromHwnd(IntPtr.Zero)) scale = dc.DpiX / 96f;
        ClientSize = new Size(Math.Min((int)(1360*scale),area.Width-60), Math.Min((int)(850*scale),area.Height-80));
        MinimumSize = new Size(Math.Min(area.Width, (int)(850*scale)), Math.Min(area.Height, (int)(480*scale)));
        AutoScaleMode = AutoScaleMode.None;
        // Keep one browser surface for the monitor so DWM can reveal already painted pixels during a drag.
        view.Size = new Size(Math.Max(area.Width, ClientSize.Width), Math.Max(area.Height, ClientSize.Height));
        BackColor = view.DefaultBackgroundColor = Color.FromArgb(238,242,247);
        view.AllowExternalDrop = false;
        Controls.Add(view);
        trayMenu.Items.Add("显示主窗口", null, (s, e) => RestoreFromBackground());
        trayMenu.Items.Add("彻底退出", null, (s, e) => RequestQuit());
        trayIcon.Text = "大肥鱼行程规划";
        trayIcon.Icon = smallIcon ?? bigIcon;
        trayIcon.ContextMenuStrip = trayMenu;
        trayIcon.MouseClick += (s, e) => { if (e.Button == MouseButtons.Left) RestoreFromBackground(); };
        trayIcon.DoubleClick += (s, e) => RestoreFromBackground();
        FormClosed += (s, e) => {
            trayIcon.Visible = false;
            trayIcon.Dispose();
            trayMenu.Dispose();
            if (smallIcon != null) smallIcon.Dispose();
            if (bigIcon != null) bigIcon.Dispose();
            Application.ExitThread();
        };
        startupTimer.Tick += (s,e) => FailStartup("等待行程首页就绪超时。");
        FormClosing += delegate(object sender, FormClosingEventArgs e) {
            if (closing) return;
            e.Cancel = true;
            if (e.CloseReason == CloseReason.WindowsShutDown || e.CloseReason == CloseReason.TaskManagerClosing) {
                RequestQuit();
                return;
            }
            if (e.CloseReason == CloseReason.UserClosing && !closeRequested) {
                HideToBackground();
                return;
            }
            RequestQuit();
        };
    }

    static void Send(string json)
    {
        try { AllowSetForegroundWindow(-1); } catch { }
        Console.WriteLine(json);
        Console.Out.Flush();
    }

    void HideToBackground()
    {
        if (closing) return;
        if (WindowState != FormWindowState.Minimized) lastExpandedState = WindowState;
        trayIcon.Visible = true;
        Hide();
        if (!shownTrayTip) {
            shownTrayTip = true;
            trayIcon.ShowBalloonTip(2500, "大肥鱼行程规划已在后台运行", "点击托盘图标或桌面快捷方式可恢复窗口；右键托盘图标可彻底退出。", ToolTipIcon.Info);
        }
    }

    void RestoreFromBackground()
    {
        if (closing) return;
        if (!pageReady) { pendingShow = true; return; }
        if (!Visible) Show();
        if (WindowState == FormWindowState.Minimized || IsIconic(Handle)) {
            ShowWindow(Handle, 9);
            WindowState = lastExpandedState;
        }
        Activate();
        BringToFront();
        SetForegroundWindow(Handle);
        if (GetForegroundWindow() != Handle) {
            TopMost = true;
            TopMost = false;
            Activate();
            SetForegroundWindow(Handle);
        }
        SendViewport(ClientSize);
    }

    void RequestQuit()
    {
        if (closing) return;
        if (!Visible || WindowState == FormWindowState.Minimized || IsIconic(Handle)) RestoreFromBackground();
        if (!closeRequested) { closeRequested = true; Send("{\"op\":\"close\"}"); }
    }

    protected override CreateParams CreateParams
    {
        get {
            var parameters = base.CreateParams;
            // The WebView child owns the client surface. Keep DWM from revealing an empty parent bitmap on restore.
            parameters.ExStyle |= 0x00200000; // WS_EX_NOREDIRECTIONBITMAP
            return parameters;
        }
    }

    protected override void OnClientSizeChanged(EventArgs e)
    {
        base.OnClientSizeChanged(e);
        if (view == null || view.Parent != this || WindowState == FormWindowState.Minimized) return;
        lastExpandedState = WindowState;
        if (ClientSize.Width > view.Width || ClientSize.Height > view.Height) {
            var monitor = Screen.FromControl(this).Bounds;
            view.Size = new Size(Math.Max(ClientSize.Width, monitor.Width), Math.Max(ClientSize.Height, monitor.Height));
        }
        SendViewport(ClientSize);
    }

    protected override void WndProc(ref Message message)
    {
        const int WM_NCCALCSIZE = 0x83;
        base.WndProc(ref message);
        if (!listening || message.Msg != WM_NCCALCSIZE || message.WParam == IntPtr.Zero || IsIconic(Handle)) return;
        var rect = (NativeRect)Marshal.PtrToStructure(message.LParam, typeof(NativeRect));
        if (rect.Left <= -10000 || rect.Top <= -10000) return;
        var next = new Size(rect.Right - rect.Left, rect.Bottom - rect.Top);
        var previous = sentViewport;
        SendViewport(next);
        // For a large expansion, allow a compositor frame for reflow before the wider client is exposed.
        if (!previous.IsEmpty && (next.Width > previous.Width * 1.2 || next.Height > previous.Height * 1.2)) DwmFlush();
    }

    void SendViewport(Size size)
    {
        if (!listening || size.Width <= 0 || size.Height <= 0 || sentViewport == size) return;
        sentViewport = size;
        view.CoreWebView2.PostWebMessageAsJson("[" + size.Width + "," + size.Height + "]");
    }

    void FailStartup(string message)
    {
        startupTimer.Stop();
        Console.Error.WriteLine(message);
        exitCode = 2;
        closing = true;
        Close();
    }

    async void Start()
    {
        try {
            startupTimer.Start();
            var env = await CoreWebView2Environment.CreateAsync(null, cacheDirectory, null);
            await view.EnsureCoreWebView2Async(env);
            var web = view.CoreWebView2;
            web.Settings.AreDevToolsEnabled = false;
            web.Settings.AreDefaultContextMenusEnabled = false;
            web.Settings.AreHostObjectsAllowed = false;
            web.Settings.IsStatusBarEnabled = false;
            web.NewWindowRequested += (s,e) => { e.Handled=true; };
            web.DownloadStarting += (s,e) => { e.Cancel=true; };
            web.PermissionRequested += (s,e) => { e.State=CoreWebView2PermissionState.Deny; };
            bool first = true;
            web.NavigationStarting += (s,e) => { e.Cancel = !first; first=false; };
            web.WebMessageReceived += (s,e) => {
                if (e.Source != "about:blank") return;
                string message = e.WebMessageAsJson;
                if (message == "\"ready-to-show\"") {
                    startupTimer.Stop();
                    pageReady = true;
                    trayIcon.Visible = true;
                    if (!Visible && !closing) Show();
                    if (pendingShow) { pendingShow = false; RestoreFromBackground(); }
                } else {
                    string clean = message.Replace("\r", "").Replace("\n", "");
                    if (clean.Contains("\"op\":\"hide_tray\"")) { HideToBackground(); return; }
                    if (clean.Contains("\"op\":\"quit_app\"")) { RequestQuit(); return; }
                    if (!listening) { listening=true; SendViewport(ClientSize); }
                    Send(clean);
                }
            };
            string html=File.ReadAllText(Path.Combine(folder,"desktop.html"))
                .Replace("/*DESKTOP_CSS*/",File.ReadAllText(Path.Combine(folder,"desktop.css")))
                .Replace("/*DESKTOP_JS*/",File.ReadAllText(Path.Combine(folder,"desktop.js")));
            html=html.Replace("__ICON__",Convert.ToBase64String(File.ReadAllBytes(Path.Combine(folder,"app.png"))));
            web.NavigateToString(html);
            var reader=new Thread(ReadController);
            reader.IsBackground=true;
            reader.Start();
        } catch(Exception ex) {
            if (!IsDisposed) FailStartup(ex.GetType().Name + ": " + ex.Message);
        }
    }

    void ReadController()
    {
        try {
            string line;
            while ((line=Console.ReadLine()) != null) {
                string msg=line;
                if (msg=="CLOSE") break;
                BeginInvoke((Action)delegate {
                    if (msg=="KEEP") closeRequested=false;
                    else if (msg=="SHOW") RestoreFromBackground();
                    else if (!closing && view.CoreWebView2 != null) view.CoreWebView2.PostWebMessageAsJson(msg);
                });
            }
        } catch (IOException) { }
          catch (InvalidOperationException) { return; }
        try { BeginInvoke((Action)delegate { closing=true; Close(); }); }
        catch (InvalidOperationException) { }
    }
}
