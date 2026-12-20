#ifdef COPS_ZLIB
#include <dlfcn.h>
#include <endian.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <zlib.h>

/* Keep the log seekable for ranges and tails. Accept one complete gzip
 * member only. The portable reader handles larger logs and concatenation.
 * gzread alone also accepts plain files and ignores trailing garbage. */
enum { GZIP_LOG_LIMIT = 4 * 1024 * 1024 };

static bool inflate_log(int input, int dest) {
    void *lib = dlopen(ZLIB_PATH, RTLD_NOW | RTLD_LOCAL);
    if (!lib) return false;
    void *start = dlsym(lib, "inflateInit2_"), *get = dlsym(lib, "inflate"), *end = dlsym(lib, "inflateEnd");
    __typeof__(&inflateInit2_) init;
    __typeof__(&inflate) decode;
    __typeof__(&inflateEnd) finish;
    _Static_assert(sizeof(start) == sizeof(init) && sizeof(get) == sizeof(decode) &&
                   sizeof(end) == sizeof(finish), "dlopen function pointer size");
    bool ok = false;
    if (!start || !get || !end) goto done;
    memcpy(&init, &start, sizeof(start));
    memcpy(&decode, &get, sizeof(get));
    memcpy(&finish, &end, sizeof(end));
    z_stream stream = {0};
    if (init(&stream, 16 + MAX_WBITS, ZLIB_VERSION, sizeof(stream)) != Z_OK) goto done;
    unsigned char data[32768], plain[32768];
    for (;;) {
        if (!stream.avail_in) {
            ssize_t n = read(input, data, sizeof(data));
            if (n <= 0 || stream.total_in + (size_t)n > GZIP_LOG_LIMIT) break;
            stream.next_in = data;
            stream.avail_in = (uInt)n;
        }
        stream.next_out = plain;
        stream.avail_out = sizeof(plain);
        int rc = decode(&stream, Z_NO_FLUSH);
        if ((rc != Z_OK && rc != Z_STREAM_END) || stream.total_out > GZIP_LOG_LIMIT ||
            !capture_block(dest, (const char *)plain, sizeof(plain) - stream.avail_out)) break;
        if (rc == Z_STREAM_END) {
            ok = !stream.avail_in && read(input, data, 1) == 0;
            break;
        }
    }
    if (finish(&stream) != Z_OK) ok = false;
done:
    dlclose(lib);
    return ok;
}
#endif

/* Document readers use positional reads on the same inflated bytes. */
static int log_fd(const char *path, struct stat *st) {
    if (!gzip_path(path)) return regular_fd(path, st);
#ifdef COPS_ZLIB
    struct rlimit limit;
    if (getrlimit(RLIMIT_FSIZE, &limit) || limit.rlim_cur < GZIP_LOG_LIMIT) return -1;
    int input = regular_fd(path, st);
    if (input < 0) return -1;
    /* The trailer can rule out a large log early. Enforce the actual limit
     * while inflating too, since the size field wraps at 4 GiB. */
    uint32_t size;
    if (st->st_size >= 18 && st->st_size <= GZIP_LOG_LIMIT &&
        pread(input, &size, sizeof(size), st->st_size - 4) == 4 && le32toh(size) <= GZIP_LOG_LIMIT) {
        int fd = memfd_create("cops-log", MFD_CLOEXEC);
        if (fd >= 0) {
            if (inflate_log(input, fd) && lseek(fd, 0, SEEK_SET) == 0 && !fstat(fd, st)) {
                close(input);
                return fd;
            }
            close(fd);
        }
    }
    close(input);
#endif
    return -1;
}

static FILE *open_log_input(const char *path) {
    struct stat st;
    int fd = log_fd(path, &st);
    if (fd < 0) return NULL;
    FILE *stream = fdopen(fd, "rb");
    if (!stream) close(fd);
    return stream;
}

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
