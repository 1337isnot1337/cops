#if (defined(__GNUC__) || defined(__clang__)) && defined(__x86_64__) && !defined(COPS_NO_AVX2)
#define COPS_AVX2
#include <immintrin.h>
__attribute__((target("avx2,popcnt")))
static uint32_t vector_count(const char *data, size_t size, char delimiter) {
    const __m256i target = _mm256_set1_epi8(delimiter);
    uint32_t count = 0;
    for (size_t i = 0; i < size; i += 32) {
        __m256i bytes = _mm256_loadu_si256((const __m256i *)(data + i));
        unsigned mask = (unsigned)_mm256_movemask_epi8(_mm256_cmpeq_epi8(bytes, target));
        count += (unsigned)__builtin_popcount(mask);
    }
    return count;
}
#endif

/* Count a whole number of vectors, then a short remainder. Each caller
 * processes bounded read buffers, including on CPUs without AVX2. */
static uint32_t block_count(const char *data, size_t size, char delimiter) {
    uint32_t count = 0;
    size_t whole = size & ~(size_t)63;
#ifdef COPS_AVX2
    if (__builtin_cpu_supports("avx2") && __builtin_cpu_supports("popcnt"))
        count = vector_count(data, whole, delimiter);
    else
#endif
        for (size_t i = 0; i < whole; ++i) count += data[i] == delimiter;
    for (size_t i = whole; i < size; ++i) count += data[i] == delimiter;
    return count;
}

static uint32_t block_newlines(const char *data, size_t size) {
    return block_count(data, size, '\n');
}

/* Stop just after the requested newline or consume the entire buffer.
 * The last line may continue into the next block. */
static inline size_t line_span(const char *data, size_t size, uint64_t want, uint64_t *count) {
    size_t pos = 0;
    *count = 0;
    /* Skip whole blocks and locate the exact boundary only in the last
       one. The caller may be asking for a short span in a large snapshot. */
    if (want >= 256 && want > size) {
        *count = block_newlines(data, size);
        return size;
    }
    while (want - *count >= 256 && size - pos >= 4096) {
        uint32_t found = block_newlines(data + pos, 4096);
        if (found >= want - *count) break;
        *count += found;
        pos += 4096;
    }
    while (*count < want && pos < size) {
        const char *p = memchr(data + pos, '\n', size - pos);
        if (!p) return size;
        pos = (size_t)(p - data) + 1;
        ++*count;
    }
    return pos;
}
