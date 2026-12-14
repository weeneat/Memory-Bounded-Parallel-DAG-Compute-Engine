/* The ideal for dagrun.shm.read_block: packs the lines of a file into a /dev/shm segment as
 * bench/shm_write.c does, then reads every block back, 7 times in each of four ways. A block is either
 * mapped, as read_block does, or copied into a buffer with pread, as bench.shm's pread_block does; then
 * either every record is copied out, as slicing does, or nothing is parsed, which leaves the system
 * calls and, for a mapped block, one read of a byte in each page.
 * build: gcc -O2 -Wall -Wextra -o work/shm_read bench/shm_read.c
 * run:   taskset -c 3 work/shm_read work/access-256MiB-seed7.csv 104857600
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
#define SEGMENT "/dev/shm/dagrun-c-shm-read"
#define CHECK(ok, what) do { if (!(ok)) perror(what), unlink(SEGMENT), exit(1); } while (0)

static size_t offsets[1 << 16], lengths[1 << 16], blocks;
static char block[BLOCK], out[BLOCK];
static volatile char sink; /* a store the compiler must keep, and so the reads that feed it */

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static size_t put(int fd, size_t used, size_t offset) { /* write one block; return the next offset */
    CHECK(pwrite(fd, block, used, offset) == (ssize_t)used, "pwrite");
    offsets[blocks] = offset, lengths[blocks++] = used;
    return offset + ((used + 4095) & ~(size_t)4095);
}

static size_t pass(int mapped, int parse) { /* read every block once; return the records copied out */
    size_t records = 0;
    for (size_t i = 0; i < blocks; i++) {
        int fd = open(SEGMENT, O_RDONLY);
        CHECK(fd >= 0, SEGMENT);
        char *p = mapped ? mmap(NULL, lengths[i], PROT_READ, MAP_SHARED, fd, offsets[i]) : block;
        CHECK(p != MAP_FAILED, "mmap");
        CHECK(mapped || pread(fd, block, lengths[i], offsets[i]) == (ssize_t)lengths[i], "pread");
        close(fd);
        for (size_t pos = 0, size; parse && pos < lengths[i]; pos += 4 + size, records++) {
            uint32_t be;
            memcpy(&be, p + pos, 4);
            size = ntohl(be);
            memcpy(out, p + pos + 4, size); /* as slicing copies a record into a new object */
            sink = out[0];
        }
        for (size_t pos = 0; mapped && !parse && pos < lengths[i]; pos += 4096) sink = p[pos];
        if (mapped) munmap(p, lengths[i]);
    }
    return records;
}

int main(int argc, char **argv) {
    if (argc != 3) return fprintf(stderr, "usage: %s FILE BYTES\n", argv[0]), 2;
    int in = open(argv[1], O_RDONLY);
    size_t size = strtoull(argv[2], NULL, 10);
    const char *data = mmap(NULL, size, PROT_READ, MAP_PRIVATE | MAP_POPULATE, in, 0);
    if (in < 0 || data == MAP_FAILED) return perror(argv[1]), 1;
    const char *end = data + size;
    while (end > data && end[-1] != '\n') end--; /* whole lines only, as the Python benchmark */
    int fd = open(SEGMENT, O_WRONLY | O_CREAT | O_EXCL, 0600);
    if (fd < 0) return perror(SEGMENT), 1; /* not CHECK: a segment already there is another run's */
    size_t used = 0, offset = 0;
    for (const char *p = data; p < end; ) {
        const char *newline = memchr(p, '\n', end - p);
        uint32_t length = newline - p, be = htonl(length);
        if (used + 4 + length > BLOCK) offset = put(fd, used, offset), used = 0;
        memcpy(block + used, &be, 4);
        memcpy(block + used + 4, p, length);
        used += 4 + length, p = newline + 1;
    }
    put(fd, used, offset);
    close(fd);
    const char *ways[4] = {"mmap, records copied out", "pread, records copied out",
                           "mmap, a byte a page read", "pread, nothing parsed"};
    for (int way = 0; way < 4; way++) {
        double times[7], t;
        size_t records = 0;
        for (int rep = 0; rep < 7; rep++) {
            double start = now();
            records = pass(way % 2 == 0, way < 2);
            times[rep] = now() - start;
        }
        for (int a = 0; a < 7; a++) /* sort the 7 times, for the median */
            for (int b = a + 1; b < 7; b++)
                if (times[b] < times[a]) t = times[a], times[a] = times[b], times[b] = t;
        printf("%-25s %zu blocks, %zu records: median %.1f ms [%.1f-%.1f], %.2f us a block\n", ways[way],
               blocks, records, times[3] * 1e3, times[0] * 1e3, times[6] * 1e3, times[3] * 1e6 / blocks);
    }
    unlink(SEGMENT);
    return 0;
}
