// Small launcher for Сплит.exe.
// The program is stored as a zip at the end of this exe.
// It is unpacked once to %LOCALAPPDATA%\Split\app-<version>, then every
// next start runs the unpacked copy at once.
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Runtime.InteropServices;
using System.Text;

class SplitLauncher
{
    static readonly byte[] Magic = Encoding.ASCII.GetBytes("SPLITPAY");

    static int Main(string[] args)
    {
        Console.OutputEncoding = Encoding.UTF8;
        string self = Process.GetCurrentProcess().MainModule.FileName;

        long payloadStart, payloadLen;
        string version;
        try
        {
            ReadTrailer(self, out payloadStart, out payloadLen, out version);
        }
        catch (Exception ex)
        {
            Console.WriteLine("Не получилось прочитать программу: " + ex.Message);
            Pause();
            return 1;
        }

        string root = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Split");
        string cache = Path.Combine(root, "app-" + version);
        string appDir = Path.Combine(cache, "Сплит");
        string inner = Path.Combine(appDir, "Сплит.exe");
        string marker = Path.Combine(cache, ".ready");

        if (!(File.Exists(inner) && File.Exists(marker) && ReadMarker(marker) == payloadLen))
        {
            Console.WriteLine("Первый запуск: распаковываю программу, это около минуты…");
            try
            {
                if (Directory.Exists(cache)) Directory.Delete(cache, true);
                Directory.CreateDirectory(cache);
                var sw = Stopwatch.StartNew();
                ExtractPayload(self, payloadStart, payloadLen, cache);
                File.WriteAllText(marker, payloadLen.ToString(), new UTF8Encoding(false));
                Console.WriteLine();
                Console.WriteLine("Распаковано за " + (int)sw.Elapsed.TotalSeconds + " с. Запускаю Сплит…");
            }
            catch (Exception ex)
            {
                Console.WriteLine("Не получилось распаковать программу: " + ex.Message);
                try { if (Directory.Exists(cache)) Directory.Delete(cache, true); } catch { }
                Pause();
                return 1;
            }
        }
        else
        {
            Console.WriteLine("Запускаю Сплит…");
        }

        // delete caches of older versions (best effort)
        try
        {
            foreach (string d in Directory.GetDirectories(root, "app-*"))
            {
                if (!string.Equals(d, cache, StringComparison.OrdinalIgnoreCase))
                {
                    try { Directory.Delete(d, true); } catch { }
                }
            }
        }
        catch { }

        Environment.SetEnvironmentVariable("SPLIT_LAUNCHER", self);
        string innerArgs = "";
        foreach (string a in args) innerArgs += " \"" + a.Replace("\"", "\\\"") + "\"";
        if (!StartInNewConsole(inner, "\"" + inner + "\"" + innerArgs, appDir))
        {
            Console.WriteLine("Не получилось запустить Сплит.exe");
            Pause();
            return 1;
        }
        return 0;
    }

    static void Pause()
    {
        // keep the window open so the user can read the error
        try { if (!Console.IsInputRedirected) Console.ReadKey(); } catch { }
    }

    static long ReadMarker(string path)
    {
        try { return long.Parse(File.ReadAllText(path).Trim()); } catch { return -1; }
    }

    static void ReadTrailer(string self, out long payloadStart, out long payloadLen, out string version)
    {
        using (var fs = new FileStream(self, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            long n = fs.Length;
            byte[] m = new byte[8];
            fs.Seek(n - 8, SeekOrigin.Begin);
            ReadFull(fs, m, 8);
            for (int i = 0; i < 8; i++) if (m[i] != Magic[i]) throw new Exception("нет данных программы");
            byte[] vl = new byte[4];
            fs.Seek(n - 12, SeekOrigin.Begin);
            ReadFull(fs, vl, 4);
            int verLen = BitConverter.ToInt32(vl, 0);
            if (verLen <= 0 || verLen > 64) throw new Exception("неверная версия");
            byte[] vb = new byte[verLen];
            fs.Seek(n - 12 - verLen, SeekOrigin.Begin);
            ReadFull(fs, vb, verLen);
            version = Encoding.UTF8.GetString(vb);
            if (version.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0) throw new Exception("неверная версия");
            byte[] pl = new byte[8];
            fs.Seek(n - 20 - verLen, SeekOrigin.Begin);
            ReadFull(fs, pl, 8);
            payloadLen = BitConverter.ToInt64(pl, 0);
            payloadStart = n - 20 - verLen - payloadLen;
            if (payloadStart < 0 || payloadLen <= 0) throw new Exception("неверный размер данных");
        }
    }

    static void ReadFull(Stream s, byte[] buf, int count)
    {
        int got = 0;
        while (got < count)
        {
            int r = s.Read(buf, got, count - got);
            if (r <= 0) throw new EndOfStreamException();
            got += r;
        }
    }

    static void ExtractPayload(string self, long start, long len, string destRoot)
    {
        string fullRoot = Path.GetFullPath(destRoot);
        using (var fs = new FileStream(self, FileMode.Open, FileAccess.Read, FileShare.Read, 1 << 20))
        using (var sub = new SubStream(fs, start, len))
        using (var zip = new ZipArchive(sub, ZipArchiveMode.Read))
        {
            int total = zip.Entries.Count, done = 0;
            foreach (var e in zip.Entries)
            {
                string dest = Path.GetFullPath(Path.Combine(fullRoot, e.FullName));
                bool inside = dest == fullRoot ||
                    dest.StartsWith(fullRoot + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);
                if (!inside) throw new Exception("неверный путь в архиве");
                if (e.FullName.EndsWith("/") || e.FullName.EndsWith("\\"))
                {
                    Directory.CreateDirectory(dest);
                }
                else
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(dest));
                    using (var src = e.Open())
                    using (var dst = new FileStream(dest, FileMode.Create, FileAccess.Write, FileShare.None, 1 << 20))
                    {
                        src.CopyTo(dst, 1 << 20);
                    }
                }
                done++;
                if (done % 3 == 0 || done == total)
                {
                    Console.Write("\rРаспаковываю… " + (done * 100 / total) + "%   ");
                }
            }
        }
    }

    // ---- process start with its own console window ----------------------

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct STARTUPINFO
    {
        public int cb;
        public string lpReserved, lpDesktop, lpTitle;
        public int dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
        public short wShowWindow, cbReserved2;
        public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct PROCESS_INFORMATION
    {
        public IntPtr hProcess, hThread;
        public int dwProcessId, dwThreadId;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool CreateProcess(string appName, StringBuilder cmdLine,
        IntPtr procAttr, IntPtr threadAttr, bool inherit, uint flags, IntPtr env,
        string cwd, ref STARTUPINFO si, out PROCESS_INFORMATION pi);

    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr h);

    static bool StartInNewConsole(string exe, string cmdLine, string cwd)
    {
        var si = new STARTUPINFO();
        si.cb = Marshal.SizeOf(typeof(STARTUPINFO));
        PROCESS_INFORMATION pi;
        const uint CREATE_NEW_CONSOLE = 0x00000010;
        const uint CREATE_UNICODE_ENVIRONMENT = 0x00000400;
        bool ok = CreateProcess(exe, new StringBuilder(cmdLine), IntPtr.Zero, IntPtr.Zero, false,
            CREATE_NEW_CONSOLE | CREATE_UNICODE_ENVIRONMENT, IntPtr.Zero, cwd, ref si, out pi);
        if (ok)
        {
            CloseHandle(pi.hProcess);
            CloseHandle(pi.hThread);
        }
        return ok;
    }

    // ---- read-only window on the payload inside this exe ----------------

    class SubStream : Stream
    {
        readonly FileStream baseStream;
        readonly long start, length;
        long pos;

        public SubStream(FileStream fs, long start, long length)
        {
            baseStream = fs;
            this.start = start;
            this.length = length;
            pos = 0;
        }

        public override bool CanRead { get { return true; } }
        public override bool CanSeek { get { return true; } }
        public override bool CanWrite { get { return false; } }
        public override long Length { get { return length; } }
        public override long Position { get { return pos; } set { Seek(value, SeekOrigin.Begin); } }
        public override void Flush() { }

        public override int Read(byte[] buffer, int offset, int count)
        {
            if (pos >= length) return 0;
            if (count > length - pos) count = (int)(length - pos);
            baseStream.Seek(start + pos, SeekOrigin.Begin);
            int r = baseStream.Read(buffer, offset, count);
            if (r > 0) pos += r;
            return r;
        }

        public override long Seek(long offset, SeekOrigin origin)
        {
            long next = origin == SeekOrigin.Begin ? offset : origin == SeekOrigin.Current ? pos + offset : length + offset;
            if (next < 0) next = 0;
            if (next > length) next = length;
            pos = next;
            return pos;
        }

        public override void SetLength(long value) { throw new NotSupportedException(); }
        public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
    }
}
