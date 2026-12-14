/* Three kernels, written as the C a Rust module would be written: same algorithm as the Python it
 * replaces, so the comparison is of the *language*, not of the design.
 *
 *  col_parse    one column of CSV text -> float64 values + an "is empty" mask.
 *               The C twin of `core.csvio.parse_value` called per cell / `float(text)`.
 *  csv_columns  a whole CSV text (a lap file, or a gunzipped raw.csv.gz) -> the wanted columns as
 *               float64 arrays + masks. The C twin of `laps.read._lean_stream_rows`' inner loop.
 *  decode_line  `laps.facts.decode_line`: "n|d0|x0|z0|dx,dz,..." -> n*3 double.
 *
 * Build:  gcc -O3 -march=native -shared -fPIC -o libtwin.so twin.c
 */
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static inline int is_blank(const char *s, const char *end) {
    while (s < end) { if (*s != ' ' && *s != '\t' && *s != '\r') return 0; s++; }
    return 1;
}

/* ---------- col_parse ---------------------------------------------------------------- */
long col_parse(const char *text, long len, int integer_kind, double *out, unsigned char *none) {
    long row = 0;
    const char *p = text, *limit = text + len;
    while (p < limit) {
        const char *nl = memchr(p, '\n', (size_t)(limit - p));
        const char *end = nl ? nl : limit;
        if (is_blank(p, end)) { none[row] = 1; out[row] = 0.0; }   /* a blank cell is an empty value */
        else {
            char buf[64];
            size_t n = (size_t)(end - p);
            if (n < sizeof buf) {
                memcpy(buf, p, n); buf[n] = 0;
                char *stop = NULL;
                double value = strtod(buf, &stop);
                if (stop == buf) { none[row] = 1; out[row] = 0.0; }
                else { none[row] = 0; out[row] = integer_kind ? trunc(value) : value; }
            } else {
                none[row] = 0;
                out[row] = integer_kind ? trunc(strtod(p, NULL)) : strtod(p, NULL);
            }
        }
        row++;
        if (!nl) break;
        p = nl + 1;
    }
    return row;
}

/* ---------- csv_columns ------------------------------------------------------------- */
/* One pass over the text; for each line, split on ',' and keep the wanted indices (which must be
 * given in non-decreasing order). A line carrying a '"' is the caller's problem, exactly as in the
 * Python this replaces. */
long csv_columns(const char *text, long len, int ncols, const int *idx, const int *integers,
                 double **out, unsigned char **none, long capacity, long *lines_seen) {
    long row = 0;
    *lines_seen = 0;
    const char *p = text, *limit = text + len;
    while (p < limit && row < capacity) {
        const char *nl = memchr(p, '\n', (size_t)(limit - p));
        const char *end = nl ? nl : limit;
        if (end > p) {
            (*lines_seen)++;
            if (*lines_seen > 1) {                       /* line 1 is the header */
                const char *at = p;
                int col = 0, k = 0;
                while (at <= end) {
                    const char *stop = memchr(at, ',', (size_t)(end - at));
                    const char *cell_end = stop ? stop : end;
                    while (k < ncols && idx[k] < col) { none[k][row] = 1; out[k][row] = 0.0; k++; }
                    if (k < ncols && idx[k] == col) {
                        if (is_blank(at, cell_end)) { none[k][row] = 1; out[k][row] = 0.0; }
                        else {
                            double value = strtod(at, NULL);
                            none[k][row] = 0;
                            out[k][row] = integers[k] ? trunc(value) : value;
                        }
                        k++;
                    }
                    if (!stop) break;
                    at = stop + 1;
                    col++;
                }
                while (k < ncols) { none[k][row] = 1; out[k][row] = 0.0; k++; }
                row++;
            }
        }
        if (!nl) break;
        p = nl + 1;
    }
    return row;
}

/* ---------- decode_line ------------------------------------------------------------- */
long decode_line(const char *s, long len, double *out, long capacity) {
    const char *p = s, *limit = s + len;
    char *stop = NULL;
    long count = strtol(p, &stop, 10);
    if (stop == p || stop >= limit || *stop != '|' || count <= 0) return 0;
    p = stop + 1;
    double d0 = strtod(p, &stop) / 100.0;                 /* the head is in centimetres */
    if (stop == p || stop >= limit || *stop != '|') return 0;
    p = stop + 1;
    long x = strtol(p, &stop, 10);
    if (stop == p || stop >= limit || *stop != '|') return 0;
    p = stop + 1;
    long z = strtol(p, &stop, 10);
    if (stop == p || stop >= limit || *stop != '|') return 0;
    p = stop + 1;                                          /* the first step pair */
    double distance = d0;
    long made = 1;
    out[0] = distance; out[1] = (double)x / 100.0; out[2] = (double)z / 100.0;
    while (p < limit && made < count && made < capacity) {
        long dx = strtol(p, &stop, 10);
        if (stop == p) break;
        p = stop;
        if (p < limit && *p == ',') p++;
        long dz = strtol(p, &stop, 10);
        if (stop == p) break;
        p = stop;
        if (p < limit && *p == ',') p++;
        distance += 2.0;
        x += dx; z += dz;
        out[3 * made] = distance;
        out[3 * made + 1] = (double)x / 100.0;
        out[3 * made + 2] = (double)z / 100.0;
        made++;
    }
    return made;
}
