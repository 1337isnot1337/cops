/* A late encoding error or Git failure can still select the Python reader.
 * Keep large JSON ranges private until we have validated the entire result. */
#include <sys/resource.h>

#ifdef COPS_LZ4
#include <dlfcn.h>
#include <lz4.h>
static __typeof__(&LZ4_compress_default) spool_pack;
static __typeof__(&LZ4_decompress_safe) spool_unpack;

static void spool_codec(void) {
    void *lib = dlopen(LZ4_PATH, RTLD_NOW | RTLD_LOCAL);
    if (!lib) return;
    void *pack = dlsym(lib, "LZ4_compress_default"), *unpack = dlsym(lib, "LZ4_decompress_safe");
    if (!pack || !unpack) {
        dlclose(lib);
        return;
    }
    _Static_assert(sizeof(pack) == sizeof(spool_pack) && sizeof(unpack) == sizeof(spool_unpack),
                   "dlopen function pointer size");
    memcpy(&spool_pack, &pack, sizeof(pack));
    memcpy(&spool_unpack, &unpack, sizeof(unpack));
}
#endif

enum { SPOOL_BLOCK = 65536 };
struct spool_size { uint32_t raw, stored; };

static bool spool_json(struct output *out) {
    if (out->size < 512 * 1024) return true;
    if (!out->spool) {
        /* Retain the bounded in-memory path when file writes can raise SIGXFSZ. */
        struct rlimit limit;
        if (getrlimit(RLIMIT_FSIZE, &limit) || limit.rlim_cur != RLIM_INFINITY) return true;
        int fd = capture_file();
        if (fd < 0) return true;
        if (!(out->spool = fdopen(fd, "w+b"))) {
            close(fd);
            return true;
        }
#ifdef COPS_LZ4
        spool_codec();
#endif
    }
#ifdef COPS_LZ4
    /* Probe again at the next flush. Compression pays off for repetitive
     * ranges, but can cost more than the rest of the read on source code. */
    bool compress = spool_pack != NULL;
#endif
    for (size_t i = 0; i < out->size; i += SPOOL_BLOCK) {
        const char *data = output_text(out) + i;
        uint32_t n = out->size - i > SPOOL_BLOCK ? SPOOL_BLOCK : (uint32_t)(out->size - i);
        struct spool_size size = {n, n};
#ifdef COPS_LZ4
        char packed[SPOOL_BLOCK / 4];
        int used = compress ? spool_pack(data, packed, (int)n, (int)n / 4) : 0;
        if (used > 0) {
            size.stored = (uint32_t)used;
            data = packed;
        } else compress = false;
#endif
        if (fwrite(&size, sizeof(size), 1, out->spool) != 1 ||
            fwrite(data, size.stored, 1, out->spool) != 1) return false;
    }
    out->size = 0;
    return true;
}

static bool publish_spool(FILE *file, struct local_save *save) {
    struct spool_size size;
    for (;;) {
        size_t n = fread(&size, 1, sizeof(size), file);
        if (!n) return feof(file) && !ferror(file);
        if (n != sizeof(size) || size.raw > SPOOL_BLOCK || size.stored > size.raw) return false;
        char raw[SPOOL_BLOCK];
#ifdef COPS_LZ4
        if (size.stored != size.raw) {
            char packed[SPOOL_BLOCK];
            if (!spool_unpack || fread(packed, size.stored, 1, file) != 1 ||
                spool_unpack(packed, raw, (int)size.stored, (int)size.raw) != (int)size.raw) return false;
        } else
#endif
        if (fread(raw, size.raw, 1, file) != 1) return false;
        if (!(save ? save_write(save, raw, size.raw) : capture_block(STDOUT_FILENO, raw, size.raw))) return false;
    }
}

static bool publish_output(struct output *out) {
    if (out->spool && !publish_spool(out->spool, NULL)) return false;
    return fwrite(output_text(out), 1, out->size, stdout) == out->size && !fflush(stdout);
}
