/*
 * Furrbyte Linux dual-console masked LUKS2 passphrase reader for initramfs.
 * Prompts simultaneously on physical VT (/dev/tty0) and serial (/dev/ttyS0)
 * when available, echoes '*' for feedback, and prints the entered passphrase
 * to stdout without echoing plaintext back to consoles.
 */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <termios.h>
#include <unistd.h>

enum { MAX_CONSOLES = 2, MAX_PASS_LEN = 511 };

struct console_fd {
    int fd;
    int is_vt;
    int has_termios;
    struct termios orig;
};

static void write_all(int fd, const char *buf, size_t len) {
    size_t off = 0;
    while (off < len) {
        ssize_t n = write(fd, buf + off, len - off);
        if (n < 0) {
            if (errno == EINTR) continue;
            break;
        }
        off += (size_t)n;
    }
}

static void broadcast(struct console_fd *cons, int count, const char *s, size_t len) {
    for (int i = 0; i < count; i++) {
        write_all(cons[i].fd, s, len);
    }
}

/* Echo masking feedback only on local VT (/dev/tty0), never on serial (avoids leaking length). */
static void broadcast_vt(struct console_fd *cons, int count, const char *s, size_t len) {
    for (int i = 0; i < count; i++) {
        if (cons[i].is_vt) {
            write_all(cons[i].fd, s, len);
        }
    }
}

static int cmdline_has_serial_ttyS0(void) {
    int fd = open("/proc/cmdline", O_RDONLY);
    if (fd < 0) return 0;
    char buf[4096];
    ssize_t n = read(fd, buf, sizeof(buf) - 1);
    close(fd);
    if (n <= 0) return 0;
    buf[n] = '\0';

    char *p = buf;
    while (*p != '\0') {
        while (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r') p++;
        if (*p == '\0') break;
        char *start = p;
        while (*p != '\0' && *p != ' ' && *p != '\t' && *p != '\n' && *p != '\r') p++;
        size_t tok_len = (size_t)(p - start);
        if (tok_len >= 13 && memcmp(start, "console=ttyS0", 13) == 0 &&
            (tok_len == 13 || start[13] == ',')) {
            return 1;
        }
    }
    return 0;
}

static void secure_zero(char *buf, size_t len) {
    volatile unsigned char *vp = (volatile unsigned char *)buf;
    for (size_t i = 0; i < len; i++) {
        vp[i] = 0;
    }
}

int main(int argc, char **argv) {
    const char *dev = (argc > 1 && argv[1][0] != '\0') ? argv[1] : "encrypted root";
    const char *attempt = (argc > 2 && argv[2][0] != '\0') ? argv[2] : "1";
    const int allow_serial = cmdline_has_serial_ttyS0();
    const char *paths[MAX_CONSOLES] = {"/dev/tty0", "/dev/ttyS0"};
    const int max_paths = allow_serial ? MAX_CONSOLES : 1;
    struct console_fd cons[MAX_CONSOLES];
    int count = 0;

    for (int i = 0; i < max_paths; i++) {
        int fd = open(paths[i], O_RDWR | O_NOCTTY | O_NONBLOCK);
        if (fd < 0) continue;
        int flags = fcntl(fd, F_GETFL, 0);
        if (flags >= 0) {
            (void)fcntl(fd, F_SETFL, flags & ~O_NONBLOCK);
        }
        cons[count].fd = fd;
        cons[count].is_vt = (i == 0);
        cons[count].has_termios = (tcgetattr(fd, &cons[count].orig) == 0);
        if (cons[count].has_termios) {
            struct termios raw = cons[count].orig;
            raw.c_iflag |= ICRNL;
            raw.c_lflag &= (tcflag_t)~(ICANON | ECHO | ISIG);
            raw.c_cc[VMIN] = 1;
            raw.c_cc[VTIME] = 0;
            (void)tcsetattr(fd, TCSANOW, &raw);
        }
        count++;
    }

    if (count == 0) {
        int fd = open("/dev/console", O_RDWR | O_NOCTTY);
        if (fd < 0) {
            dprintf(STDERR_FILENO, "Furrbyte LUKS2 passphrase (%s): ", dev);
            fd = STDIN_FILENO;
        }
        cons[0].fd = fd;
        cons[0].is_vt = 0;
        cons[0].has_termios = (tcgetattr(fd, &cons[0].orig) == 0);
        if (cons[0].has_termios) {
            struct termios raw = cons[0].orig;
            raw.c_iflag |= ICRNL;
            raw.c_lflag &= (tcflag_t)~(ICANON | ECHO | ISIG);
            raw.c_cc[VMIN] = 1;
            raw.c_cc[VTIME] = 0;
            (void)tcsetattr(fd, TCSANOW, &raw);
        }
        count = 1;
    }

    char vt_banner[768];
    int vlen = snprintf(
        vt_banner,
        sizeof(vt_banner),
        "%s"
        "\r\n"
        "\033[1;36m============================================================\033[0m\r\n"
        "\033[1;37m  Furrbyte Linux — Encrypted Disk Unlock (LUKS2)\033[0m\r\n"
        "\033[1;36m============================================================\033[0m\r\n"
        "\r\n"
        "  Enter your disk encryption password and press Enter.\r\n"
        "  (Typed characters appear as '*' ; Backspace deletes)\r\n"
        "\r\n"
        "\033[1;33mFurrbyte LUKS2 passphrase (%s):\033[0m ",
        (strcmp(attempt, "1") == 0) ? "\033[2J\033[H" : "\r\n",
        dev
    );
    char serial_prompt[256];
    int slen = snprintf(serial_prompt, sizeof(serial_prompt), "Furrbyte LUKS2 passphrase (%s): ", dev);
    for (int i = 0; i < count; i++) {
        if (cons[i].is_vt && vlen > 0) {
            size_t out_len = (size_t)vlen < sizeof(vt_banner) ? (size_t)vlen : sizeof(vt_banner) - 1;
            write_all(cons[i].fd, vt_banner, out_len);
        } else if (slen > 0) {
            size_t out_len = (size_t)slen < sizeof(serial_prompt) ? (size_t)slen : sizeof(serial_prompt) - 1;
            write_all(cons[i].fd, serial_prompt, out_len);
        }
    }

    struct pollfd pfds[MAX_CONSOLES];
    for (int i = 0; i < count; i++) {
        pfds[i].fd = cons[i].fd;
        pfds[i].events = POLLIN;
        pfds[i].revents = 0;
    }

    char pass[MAX_PASS_LEN + 1];
    size_t pass_len = 0;
    int rc = 1;

    for (;;) {
        int ready = poll(pfds, (nfds_t)count, -1);
        if (ready < 0) {
            if (errno == EINTR) continue;
            break;
        }
        int done = 0;
        for (int i = 0; i < count && !done; i++) {
            if (pfds[i].fd < 0) continue;
            if (pfds[i].revents & (POLLERR | POLLHUP | POLLNVAL)) {
                pfds[i].fd = -1;
                continue;
            }
            if (!(pfds[i].revents & POLLIN)) continue;
            unsigned char ch = 0;
            ssize_t n = read(pfds[i].fd, &ch, 1);
            if (n <= 0) {
                if (n < 0 && (errno == EAGAIN || errno == EINTR)) continue;
                pfds[i].fd = -1;
                continue;
            }
            if (ch == '\n' || ch == '\r') {
                broadcast(cons, count, "\r\n", 2);
                pass[pass_len] = '\0';
                rc = 0;
                done = 1;
                break;
            }
            if (ch == 0x03 || ch == 0x04) {
                broadcast(cons, count, "\r\n", 2);
                rc = 1;
                done = 1;
                break;
            }
            if (ch == 0x7f || ch == 0x08) {
                if (pass_len > 0) {
                    pass_len--;
                    broadcast_vt(cons, count, "\b \b", 3);
                }
                continue;
            }
            if (ch >= 0x20 && pass_len < MAX_PASS_LEN) {
                pass[pass_len++] = (char)ch;
                broadcast_vt(cons, count, "*", 1);
            }
        }
        if (done) break;
    }

    for (int i = 0; i < count; i++) {
        if (cons[i].has_termios) {
            (void)tcsetattr(cons[i].fd, TCSANOW, &cons[i].orig);
        }
        if (cons[i].fd != STDIN_FILENO) {
            close(cons[i].fd);
        }
    }

    if (rc == 0) {
        write_all(STDOUT_FILENO, pass, pass_len);
    }
    secure_zero(pass, sizeof(pass));
    return rc;
}
