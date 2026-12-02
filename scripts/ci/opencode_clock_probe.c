#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

static int (*next_clock)(clockid_t, struct timespec *);
static int use_syscall;
static atomic_int announced;
static atomic_int ahead_count;
static atomic_int initialized;

__attribute__((constructor)) static void initialize(void) {
    next_clock = dlsym(RTLD_NEXT, "clock_gettime");
    const char *mode = getenv("OD_CI_CLOCK_MODE");
    use_syscall = mode && strcmp(mode, "syscall") == 0;
    const char *target = getenv("OD_CI_CLOCK_TARGET");
    char executable[PATH_MAX];
    ssize_t length = readlink("/proc/self/exe", executable, sizeof(executable) - 1);
    if (length >= 0) executable[length] = '\0';
    atomic_store(&initialized, target && length >= 0 && strcmp(target, executable) == 0 ? 1 : 2);
}

static void record(const char *event, const char *detail) {
    const char *path = getenv("OD_CI_BOUNDARIES");
    if (!path) return;
    struct timespec wall;
    if (syscall(SYS_clock_gettime, CLOCK_REALTIME, &wall) != 0) return;
    int fd = open(path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
    if (fd < 0) return;
    char line[160];
    int length = snprintf(line, sizeof(line), "%lld.%09ld %s %ld %s\n",
                          (long long)wall.tv_sec, wall.tv_nsec, event, (long)getpid(), detail);
    if (length > 0 && (size_t)length < sizeof(line)) {
        ssize_t written = write(fd, line, (size_t)length);
        if (written != length) {
            close(fd);
            return;
        }
    }
    close(fd);
}

int clock_gettime(clockid_t id, struct timespec *value) {
    if (!atomic_load(&initialized)) return (int)syscall(SYS_clock_gettime, id, value);
    int result = next_clock ? next_clock(id, value) : (int)syscall(SYS_clock_gettime, id, value);
    if (atomic_load(&initialized) != 1) return result;
    if (id != CLOCK_MONOTONIC || result != 0) return result;
    int saved_errno = errno;
    struct timespec kernel;
    if (syscall(SYS_clock_gettime, id, &kernel) == 0) {
        long long ahead_ms = ((long long)value->tv_sec - kernel.tv_sec) * 1000
                             + (value->tv_nsec - kernel.tv_nsec) / 1000000;
        if (ahead_ms >= 10 && atomic_fetch_add(&ahead_count, 1) < 8) {
            char detail[32];
            snprintf(detail, sizeof(detail), "%lld", ahead_ms);
            record("opencode.clockAhead", detail);
        }
        if (use_syscall) *value = kernel;
        if (atomic_exchange(&announced, 1) == 0)
            record("opencode.clock", use_syscall ? "syscall" : "libc");
    }
    errno = saved_errno;
    return result;
}
