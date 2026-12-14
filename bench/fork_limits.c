// This host's cost to fork a process that exits at once, and to reap it, from a parent with a
// given number of resident MiB, without Python. Children inherit the parent's CPUs.
// Build and run: gcc -O2 -o work/fork_limits bench/fork_limits.c && taskset -c 2 work/fork_limits 8
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

enum { FORKS = 1000, REPS = 7 };

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static long faults(int who) {
    struct rusage u;
    getrusage(who, &u);
    return u.ru_minflt;
}

int main(int argc, char **argv) {
    size_t bytes = (argc > 1 ? strtoul(argv[1], NULL, 10) : 0) << 20;
    char *heap = malloc(bytes + 1);
    memset(heap, 1, bytes + 1);  // make every page resident, as a running interpreter's heap is
    long before = faults(RUSAGE_SELF);
    for (int r = 0; r < REPS; r++) {
        double t = now();
        for (int i = 0; i < FORKS; i++) {
            pid_t pid = fork();
            if (pid == 0) _exit(0);
            waitpid(pid, NULL, 0);
        }
        double us = (now() - t) / FORKS * 1e6;
        printf("%zu MiB resident: fork, exit and reap %.1f us\n", bytes >> 20, us);
    }
    printf("minor faults per fork: parent %.1f, child %.1f\n",
           (double)(faults(RUSAGE_SELF) - before) / (FORKS * REPS),
           (double)faults(RUSAGE_CHILDREN) / (FORKS * REPS));
    return heap[bytes] - 1;  // 0, and keeps the heap from being optimized away
}
