/*
 * Manual labels describe actual file leaks, not the analyzer's expected answer.
 * All paths assume valid path arguments. Helpers have no label.
 */
#include <stdio.h>

void bad_fallthrough(const char *path) {
    FILE *f = fopen(path, "r");
    if (!f) return;
    (void)fgetc(f);
}

void ok_fallthrough(const char *path) {
    FILE *f = fopen(path, "r");
    if (!f) return;
    (void)fgetc(f);
    fclose(f);
}

int bad_early(const char *path, int error) {
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    if (error) return -2;
    fclose(f);
    return 0;
}

int ok_cleanup(const char *path, int error) {
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    int rc = 0;
    if (error) { rc = -2; goto cleanup; }
    rc = fgetc(f);
cleanup:
    fclose(f);
    return rc;
}

void bad_join(int flag) {
    FILE *f = tmpfile();
    if (!f) return;
    if (flag) fclose(f);
}

void ok_join(int flag) {
    FILE *f = tmpfile();
    if (!f) return;
    if (flag) fclose(f);
    else { (void)fputc('x', f); fclose(f); }
}

void bad_alias_overwrite(void) {
    FILE *p = tmpfile();
    if (!p) return;
    FILE *q = p;
    p = NULL;
    q = NULL;
}

void ok_alias_survives(void) {
    FILE *p = tmpfile();
    if (!p) return;
    FILE *q = p;
    p = NULL;
    fclose(q);
}

void bad_overwrite(const char *a, const char *b) {
    FILE *p = fopen(a, "r");
    if (!p) return;
    p = fopen(b, "r");
    if (p) fclose(p);
}

void ok_reopen(const char *a, const char *b) {
    FILE *p = fopen(a, "r");
    if (p) fclose(p);
    p = fopen(b, "r");
    if (p) fclose(p);
}

void bad_second_open(const char *a, const char *b) {
    FILE *in = fopen(a, "r");
    if (!in) return;
    FILE *out = fopen(b, "w");
    if (!out) return;
    fclose(out);
    fclose(in);
}

void ok_second_open(const char *a, const char *b) {
    FILE *in = fopen(a, "r");
    if (!in) return;
    FILE *out = fopen(b, "w");
    if (out) fclose(out);
    fclose(in);
}

void bad_loop_continue(int n, int skip) {
    for (int i = 0; i < n; ++i) {
        FILE *f = tmpfile();
        if (!f) break;
        if (skip) continue;
        fclose(f);
    }
}

void ok_loop_continue(int n) {
    for (int i = 0; i < n; ++i) {
        FILE *f = tmpfile();
        if (!f) continue;
        fclose(f);
    }
}

void bad_loop_break(int n, int stop) {
    while (n-- > 0) {
        FILE *f = tmpfile();
        if (!f) continue;
        if (stop) break;
        fclose(f);
    }
}

void ok_loop_break(int n, int stop) {
    while (n-- > 0) {
        FILE *f = tmpfile();
        if (!f) continue;
        fclose(f);
        if (stop) break;
    }
}

void bad_do_while(int n) {
    do {
        FILE *p = tmpfile();
        if (p && fgetc(p) == EOF) return;
        if (p) fclose(p);
    } while (--n > 0);
}

void ok_do_while(int n) {
    do {
        FILE *p = tmpfile();
        if (p) fclose(p);
    } while (--n > 0);
}

void bad_short_circuit(const char *path, int skip) {
    FILE *f;
    if (!(f = fopen(path, "r")) || skip) return;
    fclose(f);
}

void ok_short_circuit(const char *path, int skip) {
    FILE *f;
    if (skip || !(f = fopen(path, "r"))) return;
    fclose(f);
}

void bad_switch(int mode) {
    FILE *f = tmpfile();
    if (!f) return;
    switch (mode) {
        case 0: fclose(f); break;
        case 1: return;
        default: fclose(f);
    }
}

void ok_switch(int mode) {
    FILE *f = tmpfile();
    if (!f) return;
    switch (mode) {
        case 0: (void)fgetc(f); /* fall through */
        case 1: fclose(f); break;
        default: fclose(f);
    }
}

void bad_shadow(void) {
    FILE *f = tmpfile();
    if (!f) return;
    {
        FILE *f = tmpfile();
        if (f) fclose(f);
    }
}

void ok_shadow(void) {
    FILE *f = tmpfile();
    if (!f) return;
    {
        FILE *f = tmpfile();
        if (f) fclose(f);
    }
    fclose(f);
}

static void close_chain(FILE *x);
static void forward_close(FILE *x) { close_chain(x); }
static void close_chain(FILE *x) { if (x) fclose(x); }
static void maybe_close(FILE *x, int done) { if (done) fclose(x); }
static void close_second(int tag, FILE *x) { (void)tag; fclose(x); }

void bad_conditional_wrapper(int done) {
    FILE *f = tmpfile();
    if (f) maybe_close(f, done);
}

void ok_wrapper(void) {
    FILE *f = tmpfile();
    if (f) close_chain(f);
}

void ok_forward_wrapper(void) {
    FILE *f = tmpfile();
    if (f) forward_close(f);
}

void ok_second_argument(void) {
    FILE *f = tmpfile();
    if (f) close_second(1, f);
}

FILE *ok_return_owner(const char *path) {
    FILE *f = fopen(path, "r");
    if (!f) return NULL;
    FILE *q = f;
    return q;
}

void bad_discard(const char *path) {
    (void)fopen(path, "r");
}

/* Boundary cases also count in the overall confusion matrix. */
void limit_ok_complement(int n) {
    FILE *f = tmpfile();
    if (!f) return;
    if (n > 0) fclose(f);
    if (n <= 0) fclose(f);
}

static FILE *make_stream(void) { return tmpfile(); }

void limit_bad_factory(void) {
    FILE *p = make_stream();
    if (p) (void)fgetc(p);
}
