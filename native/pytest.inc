/* Capture the caller's pytest process once. The in-process pytest reporter uses
 * pytest's own failure records and writes the small display to a separate fd. */
static volatile sig_atomic_t pytest_pid;

static void pytest_interrupt(int sig) {
    if (pytest_pid > 0) kill((pid_t)pytest_pid, sig);
}

static int pytest_run(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    char log[] = "/tmp/cops-pytest-XXXXXX";
    int fd = mkstemp(log);
    if (fd < 0) { perror("cops pytest log"); return 2; }
    FILE *report = tmpfile();
    char *exe = realpath("/proc/self/exe", NULL), *script = NULL;
    char **args = calloc((size_t)argc + 6, sizeof(*args));
    char number[32];
    int status = 2;
    if (!report || !exe || !args) goto setup_error;
    *strrchr(exe, '/') = 0;
    if (asprintf(&script, "%s/../cops_pytest.py", exe) < 0) goto setup_error;
    snprintf(number, sizeof(number), "%d", fileno(report));
    args[0] = "python3";
    args[1] = script;
    args[2] = number;
    args[3] = log;
    args[4] = json ? "json" : "text";
    for (int i = 0; i < argc; ++i) args[i + 5] = argv[i];
    /* Block while installing the handler and publishing the child pid. */
    sigset_t block, oldmask;
    sigemptyset(&block);
    sigaddset(&block, SIGINT);
    sigaddset(&block, SIGTERM);
    if (sigprocmask(SIG_BLOCK, &block, &oldmask) < 0) goto setup_error;
    struct sigaction forward = {.sa_handler = pytest_interrupt}, old_int, old_term;
    sigemptyset(&forward.sa_mask);
    if (sigaction(SIGINT, NULL, &old_int) < 0 || sigaction(SIGTERM, NULL, &old_term) < 0) {
        sigprocmask(SIG_SETMASK, &oldmask, NULL);
        goto setup_error;
    }
    pid_t pid = fork();
    if (pid == 0) {
        sigprocmask(SIG_SETMASK, &oldmask, NULL);
        if (dup2(fd, STDOUT_FILENO) < 0 || dup2(fd, STDERR_FILENO) < 0 ||
            fcntl(fileno(report), F_SETFD, 0) < 0) _exit(126);
        close(fd);
        execvp(args[0], args);
        int code = errno == ENOENT ? 127 : 126;
        perror("cops pytest: python3");
        _exit(code);
    }
    pytest_pid = pid;
    if (pid > 0) {
        if (old_int.sa_handler != SIG_IGN) sigaction(SIGINT, &forward, NULL);
        if (old_term.sa_handler != SIG_IGN) sigaction(SIGTERM, &forward, NULL);
    }
    sigprocmask(SIG_SETMASK, &oldmask, NULL);
    if (pid < 0) goto setup_error;
    int child = 0;
    pid_t waited;
    do waited = waitpid(pid, &child, 0); while (waited < 0 && errno == EINTR);
    pytest_pid = 0;
    sigaction(SIGINT, &old_int, NULL);
    sigaction(SIGTERM, &old_term, NULL);
    if (waited < 0) { perror("cops pytest wait"); goto done; }
    status = WIFEXITED(child) ? WEXITSTATUS(child) : 128 + WTERMSIG(child);
    int first;
    if (fseek(report, 0, SEEK_SET) == 0 && (first = fgetc(report)) != EOF) {
        /* Reporter output can include explicit pytest help. Never replay the run
         * through the fallback if it exceeds the standard C preview buffer. */
        char buf[8192];
        putchar(first);
        size_t n;
        while ((n = fread(buf, 1, sizeof(buf), report)) > 0) fwrite(buf, 1, n, stdout);
    } else {
        if (json) append(out, "{\"exit_code\":%d,\"summary\":\"pytest stopped before reporting\",\"log\":\"%s\"}\n", status, log);
        else append(out, "pytest exit %d before reporting\nlog %s\n", status, log);
    }
    goto done;
setup_error:
    perror("cops pytest");
    unlink(log);
done:
    if (report) fclose(report);
    close(fd);
    free(exe);
    free(script);
    free(args);
    return status;
}
