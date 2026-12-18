using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("RouteReplay 1.0.3 Installer")]
[assembly: AssemblyDescription("RouteReplay 1.0.3 完整安装程序")]
[assembly: AssemblyProduct("RouteReplay")]
[assembly: AssemblyCompany("RouteReplay")]
[assembly: AssemblyVersion("1.0.3.0")]
[assembly: AssemblyFileVersion("1.0.3.0")]

namespace RouteReplaySetup {
  static class Program {
    public const string AppVersion = "1.0.3";
    public static string DefaultDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "RouteReplay");

    [STAThread]
    static int Main(string[] args) {
      bool silent=false, noIcon=false, noLaunch=false;
      string dest=null;
      foreach (string raw in args) {
        string arg=raw.Trim();
        if (arg.Equals("/S", StringComparison.OrdinalIgnoreCase) || arg.Equals("/SILENT", StringComparison.OrdinalIgnoreCase)) silent=true;
        else if (arg.StartsWith("/D=", StringComparison.OrdinalIgnoreCase)) dest=arg.Substring(3).Trim().Trim('"');
        else if (arg.Equals("/NOICON", StringComparison.OrdinalIgnoreCase)) noIcon=true;
        else if (arg.Equals("/NOLAUNCH", StringComparison.OrdinalIgnoreCase)) noLaunch=true;
      }
      if (string.IsNullOrWhiteSpace(dest)) dest=DefaultDir;
      if (silent) {
        try {
          Installer.Install(dest, !noIcon, null);
          if (!noLaunch) Installer.Launch(dest);
          return 0;
        } catch (Exception ex) {
          try { File.WriteAllText(Path.Combine(Path.GetTempPath(), "RouteReplaySetup-error.txt"), ex.ToString(), Encoding.UTF8); } catch {}
          return 1;
        }
      }
      Application.EnableVisualStyles();
      Application.SetCompatibleTextRenderingDefault(false);
      Application.Run(new SetupForm());
      return 0;
    }
  }

  class Installer {
    public static string IconPath(string dest) { return Path.Combine(dest, "RouteReplay.ico"); }
    public static string VersionDir(string dest) { return Path.Combine(dest, "versions\\" + Program.AppVersion); }
    public static string Pythonw(string dest) { return Path.Combine(VersionDir(dest), @"runtime\python\pythonw.exe"); }
    public static string LaunchScript(string dest) { return Path.Combine(VersionDir(dest), @"desktop\launch.py"); }
    public static string DataDir(string dest) { return Path.Combine(dest, "data"); }

    public static void Install(string dest, bool shortcuts, Action<string,int> progress) {
      dest=Path.GetFullPath(dest).TrimEnd('\\');
      if (dest.Length <= 3) throw new Exception("安装目录无效。");
      Directory.CreateDirectory(dest);
      using (Stream res=Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip")) {
        if (res == null) throw new Exception("安装包内部资源缺失，请重新下载安装程序。");
        using (ZipArchive zip=new ZipArchive(res, ZipArchiveMode.Read)) {
          int total=zip.Entries.Count; int done=0;
          foreach (ZipArchiveEntry entry in zip.Entries) {
            string relative=entry.FullName.Replace('/', '\\');
            if (relative.EndsWith("\\")) {
              done++;
              if (progress != null) progress(relative, total==0?100:(int)(done*100L/total));
              continue;
            }
            string target=Path.GetFullPath(Path.Combine(dest, relative));
            if (!target.StartsWith(dest + "\\", StringComparison.OrdinalIgnoreCase)) throw new Exception("安装包包含非法路径：" + entry.FullName);
            Directory.CreateDirectory(Path.GetDirectoryName(target));
            entry.ExtractToFile(target, true);
            done++;
            if (progress != null) progress(relative, total==0?100:(int)(done*100L/total));
          }
        }
      }
      Directory.CreateDirectory(DataDir(dest));
      WriteUninstaller(dest);
      WriteRegistry(dest);
      if (shortcuts) CreateShortcuts(dest);
    }

    static void WriteUninstaller(string dest) {
      string script=@"$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$desktop = [Environment]::GetFolderPath('Desktop')
$programs = [Environment]::GetFolderPath('Programs')
Remove-Item -LiteralPath (Join-Path $desktop '路线回放.lnk') -Force
Remove-Item -LiteralPath (Join-Path $programs '路线回放.lnk') -Force
Remove-Item -LiteralPath (Join-Path $programs '卸载路线回放.lnk') -Force
Remove-Item -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\RouteReplay' -Recurse -Force
Start-Process cmd.exe -WindowStyle Hidden -ArgumentList '/c', ('timeout /t 2 /nobreak >nul & rmdir /s /q ""' + $root + '""')
";
      File.WriteAllText(Path.Combine(dest, "Uninstall.ps1"), script, new UTF8Encoding(true));
    }

    static void WriteRegistry(string dest) {
      using (RegistryKey key=Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\RouteReplay")) {
        key.SetValue("DisplayName", "路线回放 (RouteReplay) " + Program.AppVersion);
        key.SetValue("DisplayVersion", Program.AppVersion);
        key.SetValue("Publisher", "RouteReplay");
        key.SetValue("InstallLocation", dest);
        key.SetValue("DisplayIcon", IconPath(dest));
        key.SetValue("UninstallString", "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File \"" + Path.Combine(dest, "Uninstall.ps1") + "\"");
        key.SetValue("NoModify", 1, RegistryValueKind.DWord);
        key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
      }
    }

    static void CreateShortcuts(string dest) {
      string desktop=Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
      string programs=Environment.GetFolderPath(Environment.SpecialFolder.Programs);
      string args="-B \"" + LaunchScript(dest) + "\" --state-dir \"" + DataDir(dest) + "\"";
      string work=VersionDir(dest);
      CreateShortcut(Path.Combine(desktop, "路线回放.lnk"), Pythonw(dest), args, work, IconPath(dest), "路线回放 1.0.0");
      CreateShortcut(Path.Combine(programs, "路线回放.lnk"), Pythonw(dest), args, work, IconPath(dest), "路线回放 1.0.0");
      CreateShortcut(Path.Combine(programs, "卸载路线回放.lnk"), "powershell.exe", "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File \"" + Path.Combine(dest, "Uninstall.ps1") + "\"", dest, IconPath(dest), "卸载路线回放");
    }

    static void CreateShortcut(string link, string target, string args, string workdir, string icon, string description) {
      Type shellType=Type.GetTypeFromProgID("WScript.Shell");
      dynamic shell=Activator.CreateInstance(shellType);
      dynamic shortcut=shell.CreateShortcut(link);
      shortcut.TargetPath=target;
      shortcut.Arguments=args;
      shortcut.WorkingDirectory=workdir;
      shortcut.IconLocation=icon;
      shortcut.Description=description;
      shortcut.WindowStyle=1;
      shortcut.Save();
    }

    public static void Launch(string dest) {
      string args="-B \"" + LaunchScript(dest) + "\" --state-dir \"" + DataDir(dest) + "\"";
      ProcessStartInfo info=new ProcessStartInfo(Pythonw(dest), args);
      info.WorkingDirectory=VersionDir(dest);
      info.UseShellExecute=false;
      Process.Start(info);
    }
  }

  class SetupForm : Form {
    TextBox pathBox; Button browse, install, cancel; CheckBox launchBox; ProgressBar progress; Label status;
    bool busy=false;

    public SetupForm() {
      Text="路线回放 " + Program.AppVersion + " 安装程序";
      FormBorderStyle=FormBorderStyle.FixedDialog;
      MaximizeBox=false; MinimizeBox=true; StartPosition=FormStartPosition.CenterScreen;
      ClientSize=new Size(620, 390);
      Font=new Font("Microsoft YaHei UI", 9F);
      BackColor=Color.White;
      Label title=new Label(); title.Text="路线回放 " + Program.AppVersion; title.Font=new Font("Microsoft YaHei UI", 16F, FontStyle.Bold); title.AutoSize=true; title.Location=new Point(24, 18); Controls.Add(title);
      Label desc=new Label(); desc.Text="整体安装包：包含电脑端控制台、便携 Python、Frida 组件、Android 12 启动适配与 APK。\n需要本机已安装 MuMu 模拟器并准备 Android 12 实例；账号登录在体育应用内手动完成。"; desc.AutoSize=false; desc.Size=new Size(568, 54); desc.Location=new Point(26, 62); Controls.Add(desc);
      Label label=new Label(); label.Text="安装目录"; label.AutoSize=true; label.Location=new Point(26, 132); Controls.Add(label);
      pathBox=new TextBox(); pathBox.Text=Program.DefaultDir; pathBox.Location=new Point(26, 156); pathBox.Size=new Size(486, 26); Controls.Add(pathBox);
      browse=new Button(); browse.Text="浏览..."; browse.Location=new Point(520, 154); browse.Size=new Size(74, 30); browse.Click+=delegate { Browse(); }; Controls.Add(browse);
      launchBox=new CheckBox(); launchBox.Text="安装完成后启动路线回放"; launchBox.Checked=true; launchBox.AutoSize=true; launchBox.Location=new Point(26, 198); Controls.Add(launchBox);
      Label note=new Label(); note.Text="安装会创建桌面和开始菜单快捷方式，并登记卸载项。安装时间取决于磁盘速度。"; note.AutoSize=false; note.Size=new Size(568, 22); note.Location=new Point(26, 228); Controls.Add(note);
      progress=new ProgressBar(); progress.Location=new Point(26, 266); progress.Size=new Size(568, 18); progress.Minimum=0; progress.Maximum=100; progress.Style=ProgressBarStyle.Continuous; Controls.Add(progress);
      status=new Label(); status.Text="准备就绪。"; status.AutoSize=false; status.Size=new Size(568, 24); status.Location=new Point(26, 290); Controls.Add(status);
      install=new Button(); install.Text="安装"; install.Location=new Point(398, 336); install.Size=new Size(92, 34); install.Click+=delegate { DoInstall(); }; Controls.Add(install);
      cancel=new Button(); cancel.Text="取消"; cancel.Location=new Point(502, 336); cancel.Size=new Size(92, 34); cancel.Click+=delegate { Close(); }; Controls.Add(cancel);
      AcceptButton=install; CancelButton=cancel;
    }

    void Browse() {
      using (FolderBrowserDialog dialog=new FolderBrowserDialog()) {
        dialog.Description="选择路线回放安装目录";
        dialog.SelectedPath=pathBox.Text;
        if (dialog.ShowDialog(this)==DialogResult.OK) pathBox.Text=dialog.SelectedPath;
      }
    }

    void DoInstall() {
      if (busy) return;
      string dest=pathBox.Text.Trim();
      if (dest.Length==0) { MessageBox.Show(this, "请选择安装目录。", "路线回放", MessageBoxButtons.OK, MessageBoxIcon.Warning); return; }
      busy=true; install.Enabled=false; browse.Enabled=false; pathBox.Enabled=false; launchBox.Enabled=false; cancel.Enabled=false;
      Cursor=Cursors.WaitCursor;
      status.Text="正在安装，请稍候...";
      Application.DoEvents();
      try {
        Installer.Install(dest, true, delegate(string name, int pct) {
          progress.Value=Math.Min(100, Math.Max(0, pct));
          status.Text="正在安装：" + Path.GetFileName(name);
          Application.DoEvents();
        });
        status.Text="安装完成。"; progress.Value=100;
        Application.DoEvents();
        MessageBox.Show(this, "路线回放 " + Program.AppVersion + " 已安装到：\n" + Path.GetFullPath(dest) + "\n\n桌面快捷方式「路线回放」已创建。", "安装完成", MessageBoxButtons.OK, MessageBoxIcon.Information);
        if (launchBox.Checked) { try { Installer.Launch(dest); } catch (Exception ex) { MessageBox.Show(this, "启动失败：" + ex.Message + "\n可双击桌面快捷方式重试。", "路线回放", MessageBoxButtons.OK, MessageBoxIcon.Warning); } }
        Close();
      } catch (Exception ex) {
        MessageBox.Show(this, "安装失败：\n" + ex.Message, "路线回放", MessageBoxButtons.OK, MessageBoxIcon.Error);
        busy=false; install.Enabled=true; browse.Enabled=true; pathBox.Enabled=true; launchBox.Enabled=true; cancel.Enabled=true; Cursor=Cursors.Default; status.Text="安装失败。";
      }
    }
  }
}
