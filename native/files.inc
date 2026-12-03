#ifdef COPS_CRYPTO
#include <openssl/evp.h>
static int file_hash(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    if (argc != 1 || !simple_path(argv[0])) return DEFER;
    FILE *f = open_regular(argv[0]);
    if (!f) return DEFER;
    EVP_MD_CTX *ctx = EVP_MD_CTX_new();
    bool ok = ctx && EVP_DigestInit_ex(ctx, EVP_sha256(), NULL);
    unsigned char block[64 * 1024], digest[EVP_MAX_MD_SIZE];
    size_t n;
    while (ok && (n = fread(block, 1, sizeof(block), f)) != 0)
        ok = EVP_DigestUpdate(ctx, block, n) != 0;
    unsigned length = 0;
    ok = ok && !ferror(f) && EVP_DigestFinal_ex(ctx, digest, &length) && length == 32;
    EVP_MD_CTX_free(ctx);
    fclose(f);
    if (!ok) return DEFER;
    if (json) append(out, "{\"hash\":\"");
    for (unsigned i = 0; i < length; ++i)
        append(out, "%02x", digest[i]);
    if (json) {
        append(out, "\",\"file\":");
        json_path(out, argv[0]);
        append(out, "}");
    }
    append(out, "\n");
    return 0;
}
#endif

static int process_link(int id, int argc, char **argv, bool json, struct output *out) {
    long pid;
    if (argc != 1 || !positive(argv[0], &pid)) return DEFER;
    const char *field = id == 130 ? "cwd" : "exe";
    char path[80], target[PATH_MAX + 1];
    snprintf(path, sizeof(path), "/proc/%ld/%s", pid, field);
    ssize_t n = readlink(path, target, sizeof(target) - 1);
    if (n < 0 || n == (ssize_t)(sizeof(target) - 1)) return DEFER;
    target[n] = 0;
    if (!valid_utf8(target)) return DEFER;
    if (json) {
        append(out, "{\"%s\":", field);
        write_json_string(out, target);
        append(out, "}\n");
    } else
        append(out, "%s\n", target);
    return 0;
}
