#include <openssl/evp.h>
#include <stdbool.h>
#include <stdio.h>

bool cops_sha256(FILE *f, unsigned char *digest) {
    EVP_MD_CTX *ctx = EVP_MD_CTX_new();
    bool ok = ctx && EVP_DigestInit_ex(ctx, EVP_sha256(), NULL);
    unsigned char block[64 * 1024];
    size_t n;
    while (ok && (n = fread(block, 1, sizeof(block), f)) != 0)
        ok = EVP_DigestUpdate(ctx, block, n) != 0;
    unsigned length = 0;
    ok = ok && !ferror(f) && EVP_DigestFinal_ex(ctx, digest, &length) && length == 32;
    EVP_MD_CTX_free(ctx);
    return ok;
}
