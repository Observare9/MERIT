// Windows launcher for MERIT. No administrative rights or startup changes.
using System;
using System.IO;
using System.Reflection;
using System.Diagnostics;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using Microsoft.Win32;

[assembly:AssemblyTitle("MERIT")]
[assembly:AssemblyProduct("MERIT")]
[assembly:AssemblyDescription("MERIT desktop workspace")]
[assembly:AssemblyVersion("0.9.0.0")]
internal static class MeritWindow {
    static string Root = AppDomain.CurrentDomain.BaseDirectory;
    static string Python() {
        for(int n=15; n>=11; --n) {
            foreach(string hive in new[]{"HKEY_CURRENT_USER","HKEY_LOCAL_MACHINE"}) {
                string reg=hive+@"\Software\Python\PythonCore\3."+n+@"\InstallPath";
                string dir=Registry.GetValue(reg,"",null) as string;
                if(!String.IsNullOrEmpty(dir) && Path.IsPathRooted(dir)){
                    string file=Path.Combine(dir,"pythonw.exe");
                    if(File.Exists(file))return file;
                }
            }
            foreach(string dir in new[]{Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData)+@"\Programs\Python",Path.GetPathRoot(Environment.SystemDirectory)}) {
                string file=Path.Combine(dir,"Python3"+n,"pythonw.exe");
                if(File.Exists(file))return file;
            }
        }
        throw new FileNotFoundException("MERIT requires Python 3.11 or newer from python.org.");
    }
    static void Shortcut() {
        string path=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),"MERIT.lnk");
        string exe=Application.ExecutablePath;
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell",true));
        dynamic link=shell.CreateShortcut(path);
        if(File.Exists(path) && !String.Equals((string)link.TargetPath,exe,StringComparison.OrdinalIgnoreCase))
            throw new IOException("A different MERIT shortcut already exists on this desktop.");
        link.TargetPath=exe;
        link.WorkingDirectory=Root;
        link.Description="Open MERIT on this computer";
        link.IconLocation=exe+",0";
        link.Save();
        if(!File.Exists(path)) throw new IOException("Could not save the desktop shortcut.");
    }
    [STAThread] static int Main(string[] args) {
        bool quiet=args.Length==1 && args[0]=="--install-only";
        bool check=args.Length==1 && args[0]=="--check";
        try {
            string script=Path.Combine(Root,"merit_app.py");
            if(!File.Exists(script))throw new FileNotFoundException("Keep MERIT.exe beside merit_app.py. Use the desktop shortcut to launch it.");
            string python=Python();
            if(check)return 0;
            if(quiet){Shortcut();return 0;}
            var info=new ProcessStartInfo(python,"-E -s -B \""+script+"\"");
            info.UseShellExecute=false;
            info.WorkingDirectory=Root;
            info.CreateNoWindow=true;
            Process.Start(info);
            return 0;
        }catch(Exception err) {
            if(!quiet&&!check)MessageBox.Show(err.Message,"MERIT",MessageBoxButtons.OK,MessageBoxIcon.Error);
            return Marshal.GetHRForException(err);
        }
    }
}
