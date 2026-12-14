// This host's AF_UNIX socketpair limits between two processes on separate cores, without Python:
// round trips of a 64-byte message, with the parent's CPU time for each, then one-way transfers
// of 64 MiB in 256 KiB system calls.
// Build and run: gcc -O2 -o work/unix_limits bench/unix_limits.c && work/unix_limits [buffer] [call]
// A buffer size in bytes sets SO_SNDBUF and SO_RCVBUF on both ends (0 or none keeps the defaults);
// a call size in bytes caps each read() and write() of the transfer (default 256 KiB).
#define _GNU_SOURCE
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

enum { TRIPS = 100000, MSG = 64, BIG = 64 << 20, REPS = 7 };
static size_t call = 256 << 10;

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static double cpu(void) {  // this process's CPU time, user and system
    struct timespec t;
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static void pin(int cpu) {
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(cpu, &set);
    sched_setaffinity(0, sizeof set, &set);
}

static void move(int fd, char *p, size_t n, int sending) {  // send or receive exactly n bytes
    while (n) {
        size_t want = n < call ? n : call;
        ssize_t got = sending ? write(fd, p, want) : read(fd, p, want);
        if (got <= 0) exit(1);
        p += got, n -= got;
    }
}

int main(int argc, char **argv) {
    int sv[2], size = argc > 1 ? atoi(argv[1]) : 0;
    if (argc > 2) call = strtoul(argv[2], NULL, 10);
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, sv)) return 1;
    for (int i = 0; size && i < 2; i++) {
        setsockopt(sv[i], SOL_SOCKET, SO_SNDBUF, &size, sizeof size);
        setsockopt(sv[i], SOL_SOCKET, SO_RCVBUF, &size, sizeof size);
    }
    int child = fork() == 0, fd = sv[child];
    pin(child ? 4 : 2);
    char *buf = malloc(BIG);
    memset(buf, 'x', BIG);  // fault every page in before timing
    for (int r = 0; r < REPS; r++) {
        double t = now(), c = cpu();
        for (int i = 0; i < TRIPS; i++) {
            move(fd, buf, MSG, !child);
            move(fd, buf, MSG, child);
        }
        if (!child)
            printf("round trip %.2f us, parent CPU %.2f us\n", (now() - t) / TRIPS * 1e6,
                   (cpu() - c) / TRIPS * 1e6);
    }
    for (int r = 0; r < REPS; r++) {
        if (!child) move(fd, buf, 1, 1);  // tell the child to start, then time the whole transfer
        else move(fd, buf, 1, 0);
        double t = now();
        move(fd, buf, BIG, child);
        if (!child) printf("64 MiB one way %.2f ms, %.2f GB/s\n", (now() - t) * 1e3, BIG / (now() - t) / 1e9);
    }
    return 0;
}
