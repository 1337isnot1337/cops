/* One stateless Agent Mail JSON-RPC request. The caller owns the returned value
   and must not retry or defer after a failure (the service may have committed it).
   Only this file repeats a request, and only when the server answers a call listed in
   mail_read_only with 503. Writes, unknown tools and every other failure get one attempt. */
#define _GNU_SOURCE
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <arpa/inet.h>
#include <curl/curl.h>
#include <jansson.h>
#include <strings.h>
#include <time.h>

enum { MAIL_RESPONSE_LIMIT = 8 * 1024 * 1024 };

struct mail_body {
    CURL *curl;
    char *bytes;
    size_t len, capacity, scan, line, event;
    bool oversized;
    json_t *response;
};

static bool mail_string_is(json_t *value, const char *literal) {
    size_t length = strlen(literal);
    return json_is_string(value) && json_string_length(value) == length &&
           !memcmp(json_string_value(value), literal, length);
}

static bool mail_envelope(json_t *v) {
    return mail_string_is(json_object_get(v, "jsonrpc"), "2.0") &&
           json_integer_value(json_object_get(v, "id")) == 1 &&
           (!!json_object_get(v, "result") != !!json_object_get(v, "error"));
}

static bool mail_type(const char *actual, const char *want) {
    size_t n = strlen(want);
    return actual && !strncasecmp(actual, want, n) &&
           (!actual[n] || actual[n] == ';' || actual[n] == ' ');
}

/* Assemble the data fields of one complete SSE event, ignoring comments,
   unrelated notifications and response IDs. Lines may use LF, CRLF or CR. */
static json_t *mail_sse_event(const char *p, size_t length) {
    char *data = malloc(length + 1);
    if (!data) return NULL;
    size_t used = 0;
    const char *end = p + length;
    while (p < end) {
        const char *eol = p;
        while (eol < end && *eol != '\r' && *eol != '\n') ++eol;
        if (eol - p >= 5 && !memcmp(p, "data:", 5)) {
            p += 5;
            if (p < eol && *p == ' ') ++p;
            size_t n = (size_t)(eol - p);
            memcpy(data + used, p, n);
            used += n;
            data[used++] = '\n';
        }
        p = eol;
        while (p < end && (*p == '\r' || *p == '\n')) ++p;
    }
    json_t *obj = used ? json_loadb(data, used, JSON_REJECT_DUPLICATES | JSON_ALLOW_NUL, NULL) : NULL;
    free(data);
    if (mail_envelope(obj)) return obj;
    json_decref(obj);
    return NULL;
}

static size_t mail_write(char *data, size_t size, size_t nmemb, void *opaque) {
    struct mail_body *b = opaque;
    size_t n = size * nmemb; /* libcurl calls its write callback with size == 1 */
    if (n > MAIL_RESPONSE_LIMIT - b->len) {
        b->oversized = true;
        return 0;
    }
    if (b->len + n > b->capacity) {
        size_t cap = b->capacity ? b->capacity * 2 : 4096;
        if (cap < b->len + n) cap = b->len + n;
        if (cap > MAIL_RESPONSE_LIMIT) cap = MAIL_RESPONSE_LIMIT;
        char *next = realloc(b->bytes, cap);
        if (!next) return 0;
        b->bytes = next;
        b->capacity = cap;
    }
    if (!n) return 0;
    memcpy(b->bytes + b->len, data, n);
    b->len += n;
    char *type = NULL;
    curl_easy_getinfo(b->curl, CURLINFO_CONTENT_TYPE, &type);
    if (!mail_type(type, "text/event-stream")) return n;
    while (b->scan < b->len) {
        size_t i = b->scan++;
        char c = b->bytes[i];
        if (c != '\n' && c != '\r') continue;
        if (c == '\n' && i && b->bytes[i - 1] == '\r') {
            if (b->event == i) b->event = i + 1;
        } else if (b->line == i) {
            b->response = mail_sse_event(b->bytes + b->event, i - b->event);
            if (b->response) return 0; /* A persistent SSE stream can stay open here. */
            b->event = i + 1;
        }
        b->line = i + 1;
    }
    return n;
}

static bool mail_header(struct curl_slist **headers, const char *line) {
    struct curl_slist *next = curl_slist_append(*headers, line);
    if (next) *headers = next;
    return next != NULL;
}

/* Does the server say that the calling agent itself is missing from the project? */
static bool mail_unregistered(json_t *response, json_t *params) {
    json_t *args = json_object_get(params, "arguments"), *agent = json_object_get(args, "agent_name");
    const char *name = json_string_value(agent ? agent : json_object_get(args, "sender_name"));
    char *text = name ? json_dumps(response, JSON_ENCODE_ANY) : NULL, *refusal = NULL;
    bool found = text && asprintf(&refusal, "Agent '%s' not found in project", name) > 0 && strstr(text, refusal);
    free(refusal);
    free(text);
    return found;
}

static bool mail_loopback(const char *host) {
    struct in_addr ip;
    return !strcasecmp(host, "localhost") || !strcasecmp(host, "localhost.") ||
           !strcasecmp(host, "[::1]") ||
           (inet_pton(AF_INET, host, &ip) == 1 && (ntohl(ip.s_addr) >> 24) == 127);
}

static void mail_remote_error(json_t *err, const char *fallback) {
    json_t *message = json_is_object(err) ? json_object_get(err, "message") : err;
    const char *s = json_string_value(message), *token = getenv("COPS_MAIL_TOKEN");
    /* Remote errors may contain request headers. Never echo the configured credential. */
    if (!s || !*s || strlen(s) != json_string_length(message) || (token && *token && strstr(s, token)))
        s = fallback;
    fputs("cops: mail: ", stderr);
    for (size_t i = 0; s[i] && i < 500; ++i) {
        unsigned char c = (unsigned char)s[i];
        fputc(c < 32 || c == 127 ? ' ' : c, stderr);
    }
    fputc('\n', stderr);
}

static json_t *mail_payload(json_t *env, const char *method) {
    json_t *error = json_object_get(env, "error");
    if (error) {
        mail_remote_error(error, "JSON-RPC error");
        return NULL;
    }
    json_t *result = json_object_get(env, "result");
    if (!json_is_object(result)) {
        fputs("cops: mail: invalid JSON-RPC result\n", stderr);
        return NULL;
    }
    if (!strcmp(method, "resources/read")) return json_incref(result);
    json_t *block = json_array_get(json_object_get(result, "content"), 0);
    json_t *text = json_object_get(block, "text");
    json_t *payload = NULL;
    if (mail_string_is(json_object_get(block, "type"), "text") && json_is_string(text))
        payload = json_loadb(json_string_value(text), json_string_length(text),
                             JSON_DECODE_ANY | JSON_REJECT_DUPLICATES | JSON_ALLOW_NUL, NULL);
    if (!payload) payload = json_incref(json_object_get(result, "structuredContent"));
    error = json_object_get(payload, "error");
    if (json_is_true(json_object_get(result, "isError")) || (error && !json_is_null(error))) {
        mail_remote_error(error ? error : (payload ? payload : text), "tool call failed");
        json_decref(payload);
        return NULL;
    }
    if (!payload) fputs("cops: mail: expected a JSON tool result\n", stderr);
    return payload;
}

/* Calls that change nothing on the server. Without mark_read=false, fetch_inbox marks mail as read. */
static bool mail_read_only(const char *method, json_t *params) {
    static const char *const tools[] = {"list_agents", "fetch_inbox_events", "get_message_delivery_receipt"};
    if (!strcmp(method, "resources/read")) return true;
    json_t *name = json_object_get(params, "name");
    for (size_t i = 0; i < sizeof tools / sizeof *tools; ++i)
        if (mail_string_is(name, tools[i])) return true;
    return mail_string_is(name, "fetch_inbox") &&
           json_is_false(json_object_get(json_object_get(params, "arguments"), "mark_read"));
}

/* Wait 0.5, 1.5, then 3 seconds, each up to half as long again so that sessions spread out. */
static void mail_pause(int attempt) {
    static const long delays[] = {500, 1500, 3000};
    struct timespec now;
    clock_gettime(CLOCK_REALTIME, &now);
    long wait = delays[attempt] + now.tv_nsec / 1000 % (delays[attempt] / 2);
    nanosleep(&(struct timespec){wait / 1000, wait % 1000 * 1000000}, NULL);
}

json_t *cops_mail_rpc(const char *url, const char *method, json_t *params) {
    const char *token = getenv("COPS_MAIL_TOKEN");
    if (!url || !*url) {
        fputs("cops: mail: set COPS_MAIL_URL to the Agent Mail endpoint, as listed in your MCP configuration\n", stderr);
        return NULL;
    }
    if (strcmp(method, "tools/call") && strcmp(method, "resources/read")) {
        fputs("cops: mail: unsupported RPC method\n", stderr);
        return NULL;
    }
    if (token)
        for (const unsigned char *p = (const unsigned char *)token; *p; ++p)
            if (*p < 33 || *p > 126) {
                fputs("cops: mail: invalid bearer token\n", stderr);
                return NULL;
            }

    json_t *request = json_pack("{s:s,s:i,s:s,s:O}", "jsonrpc", "2.0", "id", 1,
                                "method", method, "params", params);
    char *body = request ? json_dumps(request, JSON_COMPACT) : NULL;
    json_decref(request);
    CURL *curl = curl_easy_init();
    CURLU *endpoint = curl_url();
    char *host = NULL, *scheme = NULL, *auth = NULL;
    struct curl_slist *headers = NULL;
    struct mail_body response = {.curl = curl};
    const char *error = "could not prepare HTTP request";
    json_t *answer = NULL;
    if (!body || !curl || !endpoint) goto done;
    if (strlen(body) > MAIL_RESPONSE_LIMIT) {
        error = "request exceeds 8 MiB";
        goto done;
    }
    if (curl_url_set(endpoint, CURLUPART_URL, url, CURLU_DISALLOW_USER) ||
        curl_url_get(endpoint, CURLUPART_SCHEME, &scheme, 0) ||
        (strcmp(scheme, "http") && strcmp(scheme, "https")) ||
        curl_url_get(endpoint, CURLUPART_HOST, &host, 0)) {
        error = "expected an HTTP(S) Agent Mail URL without embedded credentials";
        goto done;
    }
    bool local = mail_loopback(host);
    if (token && *token && !local && strcmp(scheme, "https")) {
        error = "a bearer token requires HTTPS outside loopback";
        goto done;
    }
    if (!mail_header(&headers, "Content-Type: application/json") ||
        !mail_header(&headers, "Accept: application/json, text/event-stream") ||
        !mail_header(&headers, "Expect:")) goto done;
    if (token && *token) {
        if (asprintf(&auth, "Authorization: Bearer %s", token) < 0) goto done;
        if (!mail_header(&headers, auth)) goto done;
    }
    if (curl_easy_setopt(curl, CURLOPT_CURLU, endpoint) ||
        /* Let curl negotiate only supported codings. mail_write still caps decoded bytes. */
        curl_easy_setopt(curl, CURLOPT_ACCEPT_ENCODING, "") ||
        curl_easy_setopt(curl, CURLOPT_HTTPHEADER, headers) ||
        curl_easy_setopt(curl, CURLOPT_POSTFIELDS, body) ||
        curl_easy_setopt(curl, CURLOPT_HTTP_VERSION, (long)CURL_HTTP_VERSION_1_1) ||
        curl_easy_setopt(curl, CURLOPT_FOLLOWLOCATION, 0L) ||
        (local && curl_easy_setopt(curl, CURLOPT_PROXY, "")) ||
        curl_easy_setopt(curl, CURLOPT_CONNECTTIMEOUT, 3L) ||
        curl_easy_setopt(curl, CURLOPT_TIMEOUT, 30L) ||
        curl_easy_setopt(curl, CURLOPT_NOSIGNAL, 1L) ||
        curl_easy_setopt(curl, CURLOPT_WRITEFUNCTION, mail_write) ||
        curl_easy_setopt(curl, CURLOPT_WRITEDATA, &response)) goto done;

    CURLcode rc;
    long status;
    for (int attempt = 0;; ++attempt) {
        rc = curl_easy_perform(curl);
        status = 0;
        curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &status);
        if (rc || status != 503 || attempt == 3 || !mail_read_only(method, params)) break;
        json_decref(response.response);
        free(response.bytes);
        response = (struct mail_body){.curl = curl};
        mail_pause(attempt);
    }
    if (rc && !(rc == CURLE_WRITE_ERROR && response.response)) {
        error = response.oversized ? "response exceeds 8 MiB" : curl_easy_strerror(rc);
        goto done;
    }
    if (status < 200 || status >= 300) {
        fprintf(stderr, "cops: mail: HTTP %ld\n", status);
        error = NULL;
        goto done;
    }
    char *type = NULL;
    curl_easy_getinfo(curl, CURLINFO_CONTENT_TYPE, &type);
    if (mail_type(type, "application/json") && response.len)
        response.response = json_loadb(response.bytes, response.len, JSON_REJECT_DUPLICATES | JSON_ALLOW_NUL, NULL);
    if (!mail_envelope(response.response)) {
        error = "invalid JSON-RPC response";
        goto done;
    }
    error = NULL;
    answer = mail_payload(response.response, method);
done:
    if (error) fprintf(stderr, "cops: mail: %s\n", error);
    /* The server lists similar names, which belong to other agents. */
    if (!answer && mail_unregistered(response.response, params))
        fputs("cops: this session's own agent name is not registered, so every mail command will fail. "
              "Continue without mail and do not use another agent's name\n", stderr);
    json_decref(response.response);
    free(response.bytes);
    curl_easy_cleanup(curl);
    curl_url_cleanup(endpoint);
    curl_free(host);
    curl_free(scheme);
    curl_slist_free_all(headers);
    free(auth);
    free(body);
    return answer;
}
