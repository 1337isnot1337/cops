#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "lines.inc"

#ifdef COPS_NETTLE
#include <nettle/sha2.h>

bool cops_hash_bytes(const void *data, size_t size, unsigned char *digest) {
    struct sha256_ctx ctx;
    sha256_init(&ctx);
    sha256_update(&ctx, size, data);
    sha256_digest(&ctx, digest);
    return true;
}

#else
#include <openssl/evp.h>

bool cops_hash_bytes(const void *data, size_t size, unsigned char *digest) {
    unsigned length;
    return EVP_Digest(data, size, digest, &length, EVP_sha256(), NULL) == 1 && length == 32;
}

#endif

bool cops_sha256_lines(FILE *f, unsigned char *digest, uint64_t *lines) {
#ifdef COPS_NETTLE
    struct sha256_ctx ctx;
    sha256_init(&ctx);
    bool ok = true;
#else
    EVP_MD_CTX *ctx = EVP_MD_CTX_new();
    bool ok = ctx && EVP_DigestInit_ex(ctx, EVP_sha256(), NULL);
#endif
    unsigned char block[64 * 1024];
    unsigned char last = '\n';
    uint64_t count = 0;
    size_t n;
    while (ok && (n = fread(block, 1, sizeof(block), f))) {
        if (lines) {
            count += block_newlines((const char *)block, n);
            last = block[n - 1];
        }
#ifdef COPS_NETTLE
        sha256_update(&ctx, n, block);
#else
        ok = EVP_DigestUpdate(ctx, block, n) != 0;
#endif
    }
    if (lines) *lines = count + (last != '\n');
#ifdef COPS_NETTLE
    if (ferror(f)) return false;
    sha256_digest(&ctx, digest);
    return true;
#else
    unsigned length = 0;
    ok = ok && !ferror(f) && EVP_DigestFinal_ex(ctx, digest, &length) && length == 32;
    EVP_MD_CTX_free(ctx);
    return ok;
#endif
}

bool cops_sha256(FILE *f, unsigned char *digest) {
    return cops_sha256_lines(f, digest, NULL);
}
