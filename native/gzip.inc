#ifdef COPS_ZLIB
#include <dlfcn.h>
#include <zlib.h>
#endif

struct gzip_writer {
    bool enabled;
#ifdef COPS_ZLIB
    gzFile stream;
    __typeof__(&gzwrite) write_gz;
    __typeof__(&gzclose) close_gz;
#endif
};

/* gzdopen owns its descriptor. Keep the original for the caller to close
 * or publish after the gzip trailer has been written successfully. */
static bool gzip_begin(struct gzip_writer *s, int dest) {
    if (!s->enabled) return true;
#ifdef COPS_ZLIB
    void *lib = dlopen(ZLIB_PATH, RTLD_NOW | RTLD_LOCAL);
    if (!lib) return false;
    void *start = dlsym(lib, "gzdopen"), *put = dlsym(lib, "gzwrite"), *finish = dlsym(lib, "gzclose");
    if (!start || !put || !finish) return false;
    __typeof__(&gzdopen) open_gz;
    _Static_assert(sizeof(start) == sizeof(open_gz) && sizeof(put) == sizeof(s->write_gz) &&
                   sizeof(finish) == sizeof(s->close_gz), "dlopen function pointer size");
    memcpy(&open_gz, &start, sizeof(start));
    memcpy(&s->write_gz, &put, sizeof(put));
    memcpy(&s->close_gz, &finish, sizeof(finish));
    /* Let gzwrite/gzclose report file size limits before publication. */
    if (signal(SIGXFSZ, SIG_IGN) == SIG_ERR) return false;
    int fd = fcntl(dest, F_DUPFD_CLOEXEC, 3);
    if (fd < 0) return false;
    if ((s->stream = open_gz(fd, "wb1"))) return true;
    close(fd);
#else
    (void)dest;
#endif
    return false;
}

static bool gzip_finish(struct gzip_writer *s) {
#ifdef COPS_ZLIB
    if (s->stream) {
        int status = s->close_gz(s->stream);
        s->stream = NULL;
        return status == Z_OK;
    }
#else
    (void)s;
#endif
    return true;
}

static bool write_block(struct gzip_writer *s, int fd, const char *data, size_t size) {
    if (!s->enabled) return capture_block(fd, data, size);
#ifdef COPS_ZLIB
    return s->stream && size <= INT_MAX && s->write_gz(s->stream, data, (unsigned)size) == (int)size;
#else
    return false;
#endif
}
