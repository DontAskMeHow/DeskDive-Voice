using System;
using System.Runtime.InteropServices;

[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator {
    int EnumAudioEndpoints(int dataFlow, int stateMask, out IntPtr devices);
    int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice device);
}

[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice {
    int Activate(ref Guid iid, int ctx, IntPtr p, out IntPtr iface);
    int OpenPropertyStore(int access, out IntPtr props);
    int GetId([MarshalAs(UnmanagedType.LPWStr)] out string id);
}

[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {
    int RegisterControlChangeNotify(IntPtr p);
    int UnregisterControlChangeNotify(IntPtr p);
    int GetChannelCount(out uint c);
    int SetMasterVolumeLevel(float level, ref Guid ctx);
    int SetMasterVolumeLevelScalar(float level, ref Guid ctx);
    int GetMasterVolumeLevel(out float level);
    int GetMasterVolumeLevelScalar(out float level);
    int SetChannelVolumeLevel(uint ch, float level, ref Guid ctx);
    int SetChannelVolumeLevelScalar(uint ch, float level, ref Guid ctx);
    int GetChannelVolumeLevel(uint ch, out float level);
    int GetChannelVolumeLevelScalar(uint ch, out float level);
    int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, ref Guid ctx);
    int GetMute([MarshalAs(UnmanagedType.Bool)] out bool pbMute);
}

[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
class MMDeviceEnumerator {}

class Program {
    static int Main(string[] args) {
        string cmd = args.Length > 0 ? args[0].ToLowerInvariant() : "status";
        var en = (IMMDeviceEnumerator)new MMDeviceEnumerator();
        IMMDevice dev;
        int hr = en.GetDefaultAudioEndpoint(1, 0, out dev); // eCapture=1, eConsole=0
        if (hr != 0) {
            Console.Error.WriteLine("GetDefaultAudioEndpoint HR=" + hr);
            return 2;
        }
        Guid iid = new Guid("5CDF2C82-841E-4546-9722-0CF74078229A");
        IntPtr pVol;
        hr = dev.Activate(ref iid, 23, IntPtr.Zero, out pVol);
        if (hr != 0) {
            Console.Error.WriteLine("Activate HR=" + hr);
            return 3;
        }
        var vol = (IAudioEndpointVolume)Marshal.GetObjectForIUnknown(pVol);
        Guid ctx = Guid.Empty;
        if (cmd == "mute") {
            return vol.SetMute(true, ref ctx) == 0 ? 0 : 4;
        }
        if (cmd == "unmute") {
            return vol.SetMute(false, ref ctx) == 0 ? 0 : 5;
        }
        if (cmd == "status") {
            bool muted;
            hr = vol.GetMute(out muted);
            if (hr != 0) return 6;
            Console.WriteLine("muted=" + muted);
            return 0;
        }
        Console.Error.WriteLine("Usage: micmute.exe [mute|unmute|status]");
        return 1;
    }
}
