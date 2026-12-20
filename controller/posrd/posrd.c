// SPDX-License-Identifier: GPL-3.0-or-later
// posrd: copy motion.out's step counters from physical RAM to the raw status disk, N times a second.
// Runs on the DDCS V3.1 controller (ARM926, Linux 2.6.35). No C library: raw EABI system calls only.
//
//   posrd STATUS_DEV PID VA HZ SECONDS [OFF_VA STRIDE]
//
// With OFF_VA and STRIDE, also copies four 32-bit words at OFF_VA + i*STRIDE (the work offsets, float32, all in
// one page) to byte 80 of the sector. Byte 96 holds a flags word: bit 0 = offsets present and plausible.
//
// VA is the virtual address of the 4 per-axis status words that precede the X,Y,Z,A counters: 512 (0x200) when the
// axis is idle, 0x200 plus low flag bits while it homes or moves (seen: 545 homing X, 529 homing Y). Every read
// checks that all four have the form 0x200..0x23f, which still rejects the wrong memory; the words are copied to
// byte 100 of the sector (int32 x4) so the reader can tell idle from busy.
// Each update reads 32 bytes (marker + counters) from /dev/mem at the page's physical address, checks the
// marker, and writes one 512-byte sector: "CNCPOS2 <seq> <ms>\n" text, counters at byte 64. It re-reads
// the page's physical address from /proc/PID/pagemap every second. On any mismatch or error it writes a
// "CNCPOS2 STOP <reason>" sector and exits. It never opens /dev/motion and never writes to memory.

typedef unsigned int u32; typedef int s32; typedef unsigned long long u64;

static long sys(long n, long a, long b, long c, long d, long e, long f) {
    register long r0 asm("r0") = a, r1 asm("r1") = b, r2 asm("r2") = c, r3 asm("r3") = d,
                  r4 asm("r4") = e, r5 asm("r5") = f, r7 asm("r7") = n;
    asm volatile("swi 0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r5), "r"(r7) : "memory");
    return r0;
}
#define SYS_exit 1
#define SYS_open 5
#define SYS_fsync 118
#define SYS_nanosleep 162
#define SYS_pread64 180
#define SYS_pwrite64 181
#define SYS_clock_gettime 263
#define O_RDONLY 0
#define O_RDWR 2

static long pread(int fd, void *b, long n, u64 off) { return sys(SYS_pread64, fd, (long)b, n, 0, (long)(u32)off, (long)(u32)(off >> 32)); }
static long pwrite(int fd, const void *b, long n, u64 off) { return sys(SYS_pwrite64, fd, (long)b, n, 0, (long)(u32)off, (long)(u32)(off >> 32)); }
static void quit(int c) { sys(SYS_exit, c, 0, 0, 0, 0, 0); for (;;); }
int raise(int s);
int raise(int s) { (void)s; quit(9); return 0; }   // libgcc's divide-by-zero handler calls this

static u32 ms_now(void) { s32 ts[2]; sys(SYS_clock_gettime, 1, (long)ts, 0, 0, 0, 0); return (u32)ts[0] * 1000u + (u32)ts[1] / 1000000u; }
static void sleep_ms(u32 ms) { s32 ts[2] = { (s32)(ms / 1000), (s32)((ms % 1000) * 1000000) }; sys(SYS_nanosleep, (long)ts, 0, 0, 0, 0, 0); }

static u32 num(const char *s) {          // decimal or 0x hex
    u32 v = 0;
    if (s[0] == '0' && s[1] == 'x') for (s += 2; *s; s++) v = v * 16 + (*s <= '9' ? *s - '0' : (*s | 32) - 'a' + 10);
    else for (; *s; s++) v = v * 10 + (*s - '0');
    return v;
}
static char *put(char *p, const char *s) { while (*s) *p++ = *s++; return p; }
static char *putu(char *p, u32 v) { char t[12]; int i = 0; do t[i++] = '0' + v % 10; while (v /= 10); while (i) *p++ = t[--i]; return p; }

static char sec[512] __attribute__((aligned(8)));
static int dev;

static void stop(const char *why) {
    for (int i = 0; i < 512; i++) sec[i] = 0;
    char *p = put(sec, "CNCPOS2 STOP "); p = put(p, why); *p = '\n';
    pwrite(dev, sec, 512, 0); sys(SYS_fsync, dev, 0, 0, 0, 0, 0);
    quit(1);
}

static int pm;
static u64 phys_of(u32 va) {             // 0 if not present
    u64 e = 0;
    if (pread(pm, &e, 8, (u64)(va >> 12) * 8) != 8) return 0;
    if (!(e >> 63)) return 0;
    return ((e & ((1ULL << 55) - 1)) << 12) | (va & 0xfff);
}

void _start_c(int argc, char **argv) {
    if (argc != 6 && argc != 8) quit(2);
    u32 ova = argc == 8 ? num(argv[6]) : 0, ostr = argc == 8 ? num(argv[7]) : 0;
    if (ova && ((ova & 3) || (ostr & 3) || ((ova & 0xfff) + 3 * ostr + 4 > 0x1000))) quit(3);
    char path[32]; char *p = put(path, "/proc/"); p = putu(p, num(argv[2])); p = put(p, "/pagemap"); *p = 0;
    u32 va = num(argv[3]), hz = num(argv[4]), secs = num(argv[5]);
    if (hz < 1 || hz > 50 || (va & 3) || ((va & 0xfff) > 0xfff - 32)) quit(3);
    dev = sys(SYS_open, (long)argv[1], O_RDWR, 0, 0, 0, 0); if (dev < 0) quit(4);
    pm = sys(SYS_open, (long)path, O_RDONLY, 0, 0, 0, 0); if (pm < 0) stop("pagemap");
    int mem = sys(SYS_open, (long)"/dev/mem", O_RDONLY, 0, 0, 0, 0); if (mem < 0) stop("devmem");
    u32 period = 1000 / hz, start = ms_now(), next = start, seq = 0, last_map = 0;
    u64 ph = 0, oph = 0;
    while (ms_now() - start < secs * 1000u) {
        u32 now = ms_now();
        if (!ph || now - last_map >= 1000) {
            ph = phys_of(va); last_map = now; if (!ph) stop("page-not-present");
            if (ova) oph = phys_of(ova);
        }
        s32 w[8];
        if (pread(mem, w, 32, ph) != 32) stop("read");
        for (int i = 0; i < 4; i++) if (((u32)w[i] & ~0x3fu) != 0x200u) {
            // Keep the evidence: the unexpected words and the counters read with them, in the usual places.
            for (int j = 0; j < 512; j++) sec[j] = 0;
            char *p = put(sec, "CNCPOS2 STOP marker"); *p = '\n';
            s32 *c = (s32 *)(sec + 64), *st = (s32 *)(sec + 100);
            for (int j = 0; j < 4; j++) { c[j] = w[4 + j]; st[j] = w[j]; }
            *(u32 *)(sec + 116) = 0x53544f50;   // "POTS": counters/words above are valid
            pwrite(dev, sec, 512, 0); sys(SYS_fsync, dev, 0, 0, 0, 0, 0);
            quit(1);
        }
        for (int i = 0; i < 512; i++) sec[i] = 0;
        p = put(sec, "CNCPOS2 "); p = putu(p, ++seq); *p++ = ' '; p = putu(p, now - start); *p = '\n';
        s32 *c = (s32 *)(sec + 64); c[0] = w[4]; c[1] = w[5]; c[2] = w[6]; c[3] = w[7];
        s32 *st = (s32 *)(sec + 100); st[0] = w[0]; st[1] = w[1]; st[2] = w[2]; st[3] = w[3];
        if (oph) {
            u32 o[4]; int ok = 1;
            for (int i = 0; i < 4; i++) {
                if (pread(mem, &o[i], 4, oph + (u64)i * ostr) != 4) { ok = 0; break; }
                u32 e = (o[i] >> 23) & 0xff;       // float32 exponent: reject NaN/inf and |v| >= 2^14 (16384)
                if (e == 0xff || e > 127 + 13) ok = 0;
            }
            if (ok) { u32 *q = (u32 *)(sec + 80); for (int i = 0; i < 4; i++) q[i] = o[i]; *(u32 *)(sec + 96) = 1; }
        }
        if (pwrite(dev, sec, 512, 0) != 512) stop("write");
        sys(SYS_fsync, dev, 0, 0, 0, 0, 0);
        next += period; now = ms_now();
        if ((s32)(next - now) > 0) sleep_ms(next - now); else next = now;   // fell behind: don't burst
    }
    for (int i = 0; i < 512; i++) sec[i] = 0;
    p = put(sec, "CNCPOS2 END "); p = putu(p, seq); *p = '\n';
    pwrite(dev, sec, 512, 0); sys(SYS_fsync, dev, 0, 0, 0, 0, 0);
    quit(0);
}

asm(".global _start\n_start:\n  ldr r0, [sp]\n  add r1, sp, #4\n  bl _start_c\n");
