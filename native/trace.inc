/* Fast path for ordinary Python tracebacks. Rich formats use the reference parser. */
static int traceback(int id, int argc, char **argv, bool json, struct output *out) {
    bool with_source = id == 25;
    const char *path = NULL;
    for (int i = 0; i < argc; ++i) {
        if (!strcmp(argv[i], "--statement"))
            with_source = true;
        else if (path || !simple_path(argv[i]))
            return DEFER;
        else
            path = argv[i];
    }
    if (!path || gzip_path(path)) return DEFER;
    FILE *f = open_regular(path);
    if (!f) return DEFER;
    regex_t frame_re, error_re;
    if (regcomp(&frame_re, "^  File \"(.*)\", line ([0-9]+)(, in (.*))?$", REG_EXTENDED)) {
        fclose(f);
        return DEFER;
    }
    if (regcomp(&error_re, "^[A-Za-z_][A-Za-z_0-9]*(\\.[A-Za-z_][A-Za-z_0-9]*)*(:.*)?$",
                REG_EXTENDED | REG_NOSUB)) {
        regfree(&frame_re);
        fclose(f);
        return DEFER;
    }
    char *line = NULL, *file = NULL, *function = NULL, *source = NULL, *exception = NULL;
    size_t cap = 0;
    long number = 0;
    bool active = false, saw_frame = false;
    int status = 0;
    ssize_t length;
    while ((length = getline(&line, &cap, f)) >= 0) {
        if ((size_t)length != strlen(line) || strchr(line, '\033') ||
            strstr(line, "Exception Group Traceback (most recent call last):")) {
            status = DEFER;
            break;
        }
        while (length && (line[length - 1] == '\r' || line[length - 1] == '\n'))
            line[--length] = 0;
        if (!strcmp(line, "Traceback (most recent call last):")) {
            free(file);
            file = NULL;
            free(function);
            function = NULL;
            free(source);
            source = NULL;
            free(exception);
            exception = NULL;
            active = true;
            saw_frame = false;
        } else if (active) {
            regmatch_t match[5];
            if (saw_frame && !strncmp(line, "    ", 4) && line[4 + strspn(line + 4, " ^~\t")]) {
                if (length > TEXT_LIMIT || !valid_utf8(line) || !(source = strdup(line + 4))) {
                    status = DEFER;
                    break;
                }
            }
            saw_frame = false;
            if (!strncmp(line, "  File ", 7) && !regexec(&frame_re, line, 5, match, 0)) {
                free(file);
                free(function);
                free(source);
                function = source = NULL;
                line[match[1].rm_eo] = line[match[2].rm_eo] = 0;
                file = strdup(line + match[1].rm_so);
                if (!file || !ascii(file) || !positive(line + match[2].rm_so, &number) ||
                    strpbrk(file, "\t\r\v\f")) {
                    status = DEFER;
                    break;
                }
                if (match[4].rm_so >= 0 && line[match[4].rm_so]) {
                    function = strdup(line + match[4].rm_so);
                    if (!function || !valid_utf8(function)) {
                        status = DEFER;
                        break;
                    }
                } else if (match[4].rm_so >= 0) {
                    status = DEFER;
                    break;
                }
                saw_frame = true;
            } else if (file && *line && !isspace((unsigned char)*line)) {
                if (!valid_utf8(line) || regexec(&error_re, line, 0, NULL, 0)) {
                    status = DEFER;
                    break;
                }
                size_t n = strcspn(line, ":");
                char *head = strndup(line, n);
                if (!head) {
                    status = DEFER;
                    break;
                }
                const char *last = strrchr(head, '.');
                last = last ? last + 1 : head;
                bool ok = (line[n] == ':' || isupper((unsigned char)*last)) && strcmp(last, "DEBUG") &&
                          strcmp(last, "INFO") && strcmp(last, "WARN") && strcmp(last, "WARNING") &&
                          strcmp(last, "ERROR") && strcmp(last, "CRITICAL") && strcmp(last, "FATAL");
                free(head);
                if (!ok || length > TEXT_LIMIT || !(exception = strdup(line))) {
                    status = DEFER;
                    break;
                }
                active = false;
            }
        }
    }
    if (active || ferror(f)) status = DEFER;
    if (status != DEFER) {
        if (json) {
            append(out, "{\"file\":");
            json_path(out, path);
            append(out, ",\"frame\":");
            if (exception) {
                append(out, "{\"file\":");
                write_json_string(out, file);
                append(out, ",\"line\":%ld,\"function\":", number);
                if (function)
                    write_json_string(out, function);
                else
                    append(out, "null");
                append(out, "}");
            } else
                append(out, "null");
            append(out, ",\"exception\":");
            if (exception)
                write_json_string(out, exception);
            else
                append(out, "null");
            if (with_source) {
                append(out, ",\"statement\":");
                if (source)
                    write_json_string(out, source);
                else
                    append(out, "null");
            }
            append(out, "}\n");
        } else if (exception) {
            if (!*file) status = DEFER;
            for (const char *c = file; *c; ++c)
                if (!isprint((unsigned char)*c)) status = DEFER;
            append(out, "%s:%ld%s%s\n%s\n", file, number, function ? " in " : "",
                   function ? function : "", exception);
            if (with_source) append(out, "%s\n", source ? source : "[no recorded source line]");
        }
        if (status != DEFER) status = !exception || (with_source && !source);
    }
    regfree(&frame_re);
    regfree(&error_re);
    free(line);
    free(file);
    free(function);
    free(source);
    free(exception);
    fclose(f);
    return status;
}
