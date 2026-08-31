/* bench_mmaplock.c - mmap_lock contention benchmark (normal C + pthreads).
 * writers: mmap(4KB)+munmap loop  -> mmap_lock WRITE traffic
 * readers: fault pages of a shared region + madvise(DONTNEED) -> READ traffic
 * writers start slightly BEFORE readers (gap_us, default 3000)
 * Output: wall_us=.. writers=.. wmin/wmax/wsum readers=.. rmin/rmax/rsum
 * Build: aarch64-linux-gnu-gcc -static -O2 -pthread -o bench_mmaplock bench_mmaplock.c
 */
#include <pthread.h>
#include <sys/mman.h>
#include <time.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdatomic.h>

#define PAGE 4096
#define MAX_THREADS 128

static int n_writers = 8, n_readers = 8, iters = 1000, gap_us = 3000;
static size_t region_bytes = 512UL << 20;
static char *region;           /* shared region (used when shared_mode=1) */
static char **reader_regions; /* per-reader private region (shared_mode=0) */
static size_t reader_region_bytes;
static int shared_mode = 0;    /* -s: all readers fault the SAME region/VMA */
static atomic_int go = 0;
static long readers_go_at;

typedef struct { int kind; long us; } result_t;
static result_t results[MAX_THREADS];
static int nthreads;

static long now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000000L + ts.tv_nsec / 1000L;
}

static void *writer_work(void *arg) {
    long idx = (long)arg;
    while (!atomic_load_explicit(&go, memory_order_acquire)) {}
    long t0 = now_us(), i;
    for (i = 0; i < iters; i++) {
        void *a = mmap(NULL, PAGE, PROT_READ | PROT_WRITE,
                       MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (a != MAP_FAILED) munmap(a, PAGE);
    }
    results[idx].us = now_us() - t0;
    return NULL;
}

static void *reader_work(void *arg) {
    long idx = (long)arg;
    long rn = idx - n_writers;              /* reader number, not thread idx */
    char *my;
    size_t my_bytes;
    if (shared_mode) { my = region; my_bytes = region_bytes; }
    else { my = reader_regions[rn]; my_bytes = reader_region_bytes; }
    while (!atomic_load_explicit(&go, memory_order_acquire)) {}
    while (now_us() < readers_go_at) sched_yield();
    long t0 = now_us(), i;
    size_t p;
    volatile char sink = 0;
    for (i = 0; i < iters; i++) {
        for (p = 0; p < my_bytes; p += PAGE) sink += my[p];
        madvise(my, my_bytes, MADV_DONTNEED);
    }
    results[idx].us = now_us() - t0;
    return NULL;
}

static long atol_(const char *p) {
    long v = 0;
    while (*p >= '0' && *p <= '9') v = v * 10 + (*p++ - '0');
    return v;
}

int main(int argc, char **argv) {
    for (int i = 1; i < argc; i++) {
        if (argv[i][0] == '-' && argv[i][1] == 'w') n_writers = atol_(argv[++i]);
        else if (argv[i][0] == '-' && argv[i][1] == 'r') n_readers = atol_(argv[++i]);
        else if (argv[i][0] == '-' && argv[i][1] == 'i') iters = atol_(argv[++i]);
        else if (argv[i][0] == '-' && argv[i][1] == 'm') region_bytes = atol_(argv[++i]) << 20;
        else if (argv[i][0] == '-' && argv[i][1] == 'g') gap_us = atol_(argv[++i]);
        else if (argv[i][0] == '-' && argv[i][1] == 's') shared_mode = 1;
    }
    if (n_writers < 1) n_writers = 1;
    if (n_readers < 1) n_readers = 1;
    nthreads = n_writers + n_readers;
    if (nthreads > MAX_THREADS) {
        fprintf(stderr, "too many threads\n"); return 1;
    }

    /* each reader gets its OWN private region of region_bytes (per-reader
       size), so total faults scale linearly with reader count */
    reader_region_bytes = region_bytes;
    reader_regions = calloc(n_readers, sizeof(char*));
    for (int r = 0; r < n_readers; r++) {
        reader_regions[r] = mmap(NULL, reader_region_bytes, PROT_READ | PROT_WRITE,
                                 MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (reader_regions[r] == MAP_FAILED) { perror("reader region mmap"); return 1; }
        { volatile char sink = 0; size_t p;
          for (p = 0; p < reader_region_bytes; p += PAGE) sink += reader_regions[r][p]; }
    }

    pthread_t th[MAX_THREADS];
    int tidx = 0;
    for (int i = 0; i < n_writers; i++) { results[tidx].kind = 0; pthread_create(&th[tidx], NULL, writer_work, (void*)(long)tidx); tidx++; }
    for (int i = 0; i < n_readers; i++) { results[tidx].kind = 1; pthread_create(&th[tidx], NULL, reader_work, (void*)(long)tidx); tidx++; }

    long t0 = now_us();
    readers_go_at = t0 + gap_us;
    atomic_store_explicit(&go, 1, memory_order_release);

    for (int i = 0; i < nthreads; i++) pthread_join(th[i], NULL);
    long wall = now_us() - t0;

    long wmin=0, wmax=0, wsum=0, rmin=0, rmax=0, rsum=0;
    int wc=0, rc=0;
    for (int i = 0; i < nthreads; i++) {
        long d = results[i].us;
        if (results[i].kind == 0) {
            if (!wc || d < wmin) wmin = d; if (!wc || d > wmax) wmax = d; wsum += d; wc++;
        } else {
            if (!rc || d < rmin) rmin = d; if (!rc || d > rmax) rmax = d; rsum += d; rc++;
        }
    }
    printf("wall_us=%ld writers=%d wmin=%ld wmax=%ld wsum=%ld readers=%d rmin=%ld rmax=%ld rsum=%ld\n",
           wall, wc, wmin, wmax, wsum, rc, rmin, rmax, rsum);
    return 0;
}
