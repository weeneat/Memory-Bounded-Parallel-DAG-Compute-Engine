/* The ideal for dagrun.shm.BlockWriter: pack the lines of a file, each behind a 4-byte big-endian
 * length, into blocks of at most 64 KiB, and pwrite each block into a new /dev/shm segment at a
 * multiple of 4096 bytes. Times the whole life of a segment, then its deletion alone. Then writes
 * as many full blocks without packing anything: the kernel's share.
 *
 * build: gcc -O2 -Wall -Wextra -o work/shm_write bench/shm_write.c
 * run:   taskset -c 3 work/shm_write work/access-256MiB-seed7.csv 104857600
 */
#include <arpa/inet.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define BLOCK (64 * 1024)
#define SEGMENT "/dev/shm/dagrun-c-shm-write"

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

int main(int argc, char **argv) {
    if (argc != 3) return fprintf(stderr, "usage: %s FILE BYTES\n", argv[0]), 2;
    int in = open(argv[1], O_RDONLY);
    size_t size = strtoull(argv[2], NULL, 10);
    const char *data = mmap(NULL, size, PROT_READ, MAP_PRIVATE | MAP_POPULATE, in, 0);
    if (in < 0 || data == MAP_FAILED) return perror(argv[1]), 1;
    const char *end = data + size;
    while (end > data && end[-1] != '\n') end--; /* whole lines only, as the Python benchmark */
    static char block[BLOCK];
    size_t blocks = 0;
    for (int rep = 0; rep < 7; rep++) {
        double start = now();
        int fd = open(SEGMENT, O_WRONLY | O_CREAT | O_EXCL, 0600);
        if (fd < 0) return perror(SEGMENT), 1;
        size_t used = 0, offset = 0, records = 0, payload = 0;
        blocks = 0;
        for (const char *p = data; p < end; records++) {
            const char *newline = memchr(p, '\n', end - p);
            uint32_t length = newline - p, be = htonl(length);
            if (used + 4 + length > BLOCK) { /* every line here is far shorter than a block */
                if (pwrite(fd, block, used, offset) != (ssize_t)used) return perror("pwrite"), 1;
                offset += (used + 4095) & ~(size_t)4095, used = 0, blocks++;
            }
            memcpy(block + used, &be, 4);
            memcpy(block + used + 4, p, length);
            used += 4 + length, payload += length, p = newline + 1;
        }
        if (used && pwrite(fd, block, used, offset) != (ssize_t)used) return perror("pwrite"), 1;
        blocks += used > 0;
        close(fd);
        double written = now();
        unlink(SEGMENT);
        double done = now();
        printf("%zu records, %zu payload bytes, %zu blocks: %.1f ms, of which unlink %.1f ms; "
               "%.1f ns a record\n", records, payload, blocks, (done - start) * 1e3,
               (done - written) * 1e3, (done - start) * 1e9 / records);
    }
    for (int rep = 0; rep < 7; rep++) {
        double start = now();
        int fd = open(SEGMENT, O_WRONLY | O_CREAT | O_EXCL, 0600);
        for (size_t i = 0; i < blocks; i++)
            if (pwrite(fd, block, BLOCK, i * BLOCK) != BLOCK) return perror("pwrite"), 1;
        close(fd);
        double written = now();
        unlink(SEGMENT);
        printf("%zu full blocks, no packing: %.1f ms, then unlink %.1f ms; %.2f GB/s\n", blocks,
               (written - start) * 1e3, (now() - written) * 1e3, blocks * BLOCK / (written - start) / 1e9);
    }
    return 0;
}
