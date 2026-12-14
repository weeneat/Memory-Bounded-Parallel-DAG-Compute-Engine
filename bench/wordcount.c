// This host's word count without Python, on one core: split a file on the ASCII whitespace that
// bytes.split() uses and count each distinct word in an open-addressing hash table.
// Build and run: gcc -O2 -o work/wordcount bench/wordcount.c && taskset -c 2 work/wordcount FILE
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>

enum { SLOTS = 1 << 17, REPS = 7 };  // a power of two, 2.6 times the 50,000-word vocabulary

static struct slot { const char *word; uint32_t len, count; } table[SLOTS];

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static int space(unsigned char c) { return c == ' ' || (c >= '\t' && c <= '\r'); }  // \t\n\v\f\r

static size_t count(const char *p, const char *end, size_t *distinct) {  // returns the words seen
    size_t words = 0;
    memset(table, 0, sizeof table);
    *distinct = 0;
    for (;;) {
        while (p < end && space(*p)) p++;
        if (p == end) return words;
        const char *w = p;
        uint64_t h = 14695981039346656037u;  // FNV-1a over the word's bytes
        while (p < end && !space(*p)) h = (h ^ (unsigned char)*p++) * 1099511628211u;
        uint32_t len = p - w;
        struct slot *s = &table[h & (SLOTS - 1)];
        while (s->word && (s->len != len || memcmp(s->word, w, len)))  // linear probing
            s = s + 1 < table + SLOTS ? s + 1 : table;
        if (!s->word) *s = (struct slot){w, len, 0}, ++*distinct;
        s->count++, words++;
    }
}

int main(int argc, char **argv) {
    struct stat st;
    int fd = argc > 1 ? open(argv[1], O_RDONLY) : -1;
    if (fd < 0 || fstat(fd, &st)) return 1;
    // MAP_POPULATE maps every page of the cached file now, so no timed read takes a page fault.
    const char *data = mmap(NULL, st.st_size, PROT_READ, MAP_PRIVATE | MAP_POPULATE, fd, 0);
    if (data == MAP_FAILED) return 1;
    for (int r = 0; r < REPS; r++) {
        size_t distinct;
        double t = now();
        size_t words = count(data, data + st.st_size, &distinct);
        t = now() - t;
        printf("%zu words, %zu distinct: %.1f ms, %.2f ns per word, %.2f GB/s\n", words, distinct,
               t * 1e3, t / words * 1e9, st.st_size / t / 1e9);
    }
    return 0;
}
