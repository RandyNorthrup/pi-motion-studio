/* The light show engine: runs MilkDrop presets and turns them into triangles.
 *
 * A preset is a set of small programs. They set numbers for every frame, for every
 * point of a grid that bends the last picture, and for every point of waves and
 * shapes. That is up to a million steps per frame, which Python cannot do on a
 * Raspberry Pi. The translator (eel.py) turns the text of a preset into the steps
 * that ``run`` executes here, or ``run_lanes`` for up to 64 points at once. Steps
 * can only reach their own numbers, so a broken preset cannot do any harm.
 *
 * Python calls ``hear`` with the newest sound and then ``frame``, and draws the
 * result: the grid, and a list of quads. native.py builds this file when needed.
 */
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API __attribute__((visibility("default")))
#endif

enum { COLUMNS = 48, ROWS = 27, POINTS = (COLUMNS + 1) * (ROWS + 1), LANES = 64, ROW = (COLUMNS + 4) & ~3 };
enum { SAMPLES = 576, SHOWN = 480, WINDOW = 1024, SPECTRUM = 512, MOST = 2 * 1024 + 8 };
enum { BLOCK = 1 << 16, BLOCKS = 16, QS = 32, TS = 8 };
#define WIDTH 1280.0f
#define HEIGHT 720.0f
#define ASPECT (HEIGHT / WIDTH)
#define PI 3.14159265358979323846
#define NEARLY 0.00001     /* how MilkDrop compares numbers */
#define STEPS 3000000      /* in one frame, against endless loops */
#define THIN 0.8f          /* half the width of a line */
#define THICK 1.7f

/* Numbers that programs know by name. Python reads this list with ``names``.
   A name with a dot is a value from the preset file that programs cannot see. */
#define NAMES(X) \
    X(time) X(fps) X(frame) X(progress) X(bass) X(mid) X(treb) X(bass_att) X(mid_att) X(treb_att) \
    X(meshx) X(meshy) X(pixelsx) X(pixelsy) X(aspectx) X(aspecty) X(monitor) \
    X(q1) X(q2) X(q3) X(q4) X(q5) X(q6) X(q7) X(q8) X(q9) X(q10) X(q11) X(q12) X(q13) X(q14) X(q15) X(q16) \
    X(q17) X(q18) X(q19) X(q20) X(q21) X(q22) X(q23) X(q24) X(q25) X(q26) X(q27) X(q28) X(q29) X(q30) X(q31) X(q32) \
    X(t1) X(t2) X(t3) X(t4) X(t5) X(t6) X(t7) X(t8) \
    X(zoom) X(zoomexp) X(rot) X(warp) X(cx) X(cy) X(dx) X(dy) X(sx) X(sy) \
    X(x) X(y) X(rad) X(ang) \
    X(decay) X(gamma) X(echo_zoom) X(echo_alpha) X(echo_orient) \
    X(wave_a) X(wave_r) X(wave_g) X(wave_b) X(wave_x) X(wave_y) X(wave_mystery) \
    X(ob_size) X(ob_r) X(ob_g) X(ob_b) X(ob_a) X(ib_size) X(ib_r) X(ib_g) X(ib_b) X(ib_a) \
    X(mv_x) X(mv_y) X(mv_dx) X(mv_dy) X(mv_l) X(mv_r) X(mv_g) X(mv_b) X(mv_a) \
    X(wave_mode) X(wave_usedots) X(wave_thick) X(wave_additive) X(wave_brighten) \
    X(wrap) X(darken_center) X(brighten) X(darken) X(solarize) X(invert) \
    X(blur1_min) X(blur1_max) X(blur2_min) X(blur2_max) X(blur3_min) X(blur3_max) X(blur1_edge_darken) \
    X(sample) X(value1) X(value2) X(samples) X(r) X(g) X(b) X(a) X(r2) X(g2) X(b2) X(a2) \
    X(border_r) X(border_g) X(border_b) X(border_a) \
    X(sides) X(thick) X(textured) X(additive) X(instance) X(num_inst) X(tex_ang) X(tex_zoom)
#define HIDDEN(X) \
    X(wave_scale) X(wave_smoothing) X(wave_by_volume) X(wave_volume_low) X(wave_volume_high) \
    X(warp_speed) X(warp_scale) X(shade) \
    X(sep) X(scaling) X(smoothing) X(spectrum) X(dots)

#define ENTRY(name) V_##name,
enum { NAMES(ENTRY) KNOWN, HIDDEN_BASE = KNOWN - 1, HIDDEN(ENTRY) VARIABLES };
#undef ENTRY

#define OPERATIONS(X) \
    X(END) X(MOV) X(ADD) X(SUB) X(MUL) X(DIV) X(MOD) X(BITOR) X(BITAND) X(BITXOR) X(SHL) X(SHR) X(POW) X(NEG) \
    X(SIN) X(COS) X(TAN) X(ASIN) X(ACOS) X(ATAN) X(ATAN2) X(SQR) X(SQRT) X(INVSQRT) X(EXP) X(LOG) X(LOG10) \
    X(ABS) X(MIN) X(MAX) X(SIGN) X(RAND) X(INT) X(FLOOR) X(CEIL) X(SIGMOID) \
    X(BNOT) X(BOR) X(BAND) X(EQUAL) X(NOTEQUAL) X(ABOVE) X(BELOW) X(ATLEAST) X(ATMOST) \
    X(JUMP) X(UNLESS) X(WHEN) X(COUNT) X(LOAD) X(STORE) X(GLOAD) X(GSTORE) X(RLOAD) X(RSTORE) X(MASK) X(PICK)
#define ENTRY(name) O_##name,
enum { OPERATIONS(ENTRY) OPS };
#undef ENTRY

enum { FRAME, PIXEL, WAVE, POINT, SHAPE, TOGETHER = 256 };
enum { MANY = 0x8000 };              /* in the operation of a step: its result differs between the points */

typedef struct { uint16_t op, d, a, b; } Step;
typedef float Lane[LANES] __attribute__((aligned(16)));
typedef float V4 __attribute__((vector_size(16)));
typedef int32_t I4 __attribute__((vector_size(16)));
typedef struct { double *blocks[BLOCKS]; } Memory;
typedef struct {
    int kind, registers;
    double *base, *r, t[TS];
    void *room;
    Lane *lane;                       /* the numbers of 64 points, if the program can run for many at once */
    Step *init, *main;
    Memory memory;
} Unit;
typedef struct {
    int units;
    Unit *unit;
    double q[QS], monitor, frame;
    float u[POINTS], v[POINTS];
} Preset;

typedef struct { float x, y, u, v; uint8_t color[4]; } Corner;
typedef struct { Corner corner[4]; } Quad;
typedef struct { int32_t first, count, textured; } Draw;  /* textured: 0 no, 1 yes, 2 yes and adding light, 3 see ``unite`` */
typedef struct {
    float decay, gamma, echo_zoom, echo_alpha, echo_flip_x, echo_flip_y, wrap, shade;
    float brighten, darken, solarize, invert;
    float bass, mid, treb, volume;
    float area;                       /* of the shapes, in whole pictures */
    int32_t quads, draws, work;
    float smooth[3], blur[V_blur1_edge_darken - V_blur1_min + 1], q[QS];  /* for the shaders of a preset */
} Look;

typedef struct { Quad *quads; int used, room; Draw *draws; int count, most; float area, area_limit; } Paper;

static struct {
    double time, fps;
    float wave[2][SAMPLES], spectrum[2][SPECTRUM], tone[2][SAMPLES];
    double now[3], smooth[3], usual[3], level[3], level_smooth[3];
    int heard, work;                  /* work: steps in this frame */
    Memory memory;
    double shared[100];
    uint32_t seed;
    float gx[ROW] __attribute__((aligned(16))), rad[ROWS + 1][ROW] __attribute__((aligned(16))), ang[ROWS + 1][ROW];
    int ready;
} S;

/* -- helpers ------------------------------------------------------------------ */
static double chance(void) {
    S.seed ^= S.seed << 13; S.seed ^= S.seed >> 17; S.seed ^= S.seed << 5;
    return S.seed * (1.0 / 4294967296.0);
}

static double *cell(Memory *m, double index) {
    if (!(index > -1 && index < (double)BLOCK * BLOCKS)) return NULL;
    int i = (int)(index + 0.0001), block = i / BLOCK;
    if (block >= BLOCKS) return NULL;
    if (!m->blocks[block]) m->blocks[block] = calloc(BLOCK, sizeof(double));
    return m->blocks[block] ? m->blocks[block] + i % BLOCK : NULL;
}

static void forget(Memory *m) {
    for (int i = 0; i < BLOCKS; i++) { free(m->blocks[i]); m->blocks[i] = NULL; }
}

static float within(double v, float low, float high) { return !(v > low) ? low : v < high ? (float)v : high; }
static int64_t whole(double v) { return v > -9e15 && v < 9e15 ? (int64_t)v : 0; }
/* A count like 24 / 24 may come out as 0.9999999. Move it over the edge before the part behind the point is cut off. */
static double nudge(double v) { return v + v * 1e-9; }
static float nudgef(float v) { return v + within(v * 5e-7, -0.01f, 0.01f); }
static double finite_or_zero(double v) { return isfinite(v) ? v : 0; }

/* Colors of waves and shapes roll over above 1, as in MilkDrop. Presets count on it. */
static uint8_t rolled(double v) { return (uint8_t)(whole(v * 255) & 255); }
static uint8_t capped(double v) { return (uint8_t)(within(v, 0, 1) * 255); }
static uint32_t pack(uint8_t r, uint8_t g, uint8_t b, uint8_t a) {
    uint8_t c[4] = {r, g, b, a};
    uint32_t out;
    memcpy(&out, c, 4);
    return out;
}

/* -- four numbers at once --------------------------------------------------------- */
#define ALL(v) ((V4){v, v, v, v})
#define WHOLE4(v) ((I4){v, v, v, v})
#define CHOOSE(which, yes, no) ((V4)(((which) & (I4)(yes)) | (~(which) & (I4)(no))))
#define TRUTH(which) ((V4)((which) & (I4)ALL(1.0f)))
static inline V4 abs4(V4 x) { return (V4)((I4)x & 0x7fffffff); }
static inline V4 min4(V4 a, V4 b) { return CHOOSE(a < b, a, b); }
static inline V4 max4(V4 a, V4 b) { return CHOOSE(a > b, a, b); }
static inline I4 cut4(V4 x) { return __builtin_convertvector(min4(max4(x, ALL(-2e9f)), ALL(2e9f)), I4); }
static inline V4 real4(I4 x) { return __builtin_convertvector(x, V4); }
static inline V4 nudge4(V4 x) { return x + min4(max4(x * 5e-7f, ALL(-0.01f)), ALL(0.01f)); }
static inline I4 round4(V4 x) { return cut4(x + CHOOSE(x < 0.0f, ALL(-0.5f), ALL(0.5f))); }
static inline V4 floor4(V4 x) {
    V4 y = real4(cut4(x));
    return CHOOSE(abs4(x) < 1e9f, y - TRUTH(y > x), x);
}
static inline V4 sin4(V4 x) {
    I4 turns = round4(x * (float)(1 / PI));
    V4 n = real4(turns), y = (x - n * 3.140625f) - n * 9.67653589793e-4f, z = y * y;
    y = y + y * z * (-1.6666667e-1f + z * (8.3333338e-3f + z * (-1.9841270e-4f + z * (2.7557314e-6f - z * 2.5052108e-8f))));
    y = (V4)((I4)y ^ (turns << 31));
    return min4(max4(y, ALL(-1.0f)), ALL(1.0f));
}
static inline V4 cos4(V4 x) { return sin4(x + (float)(PI / 2)); }
static inline V4 log4(V4 x) {  /* to base 2, for x > 0 */
    I4 bits = (I4)x, power = (bits >> 23) - 127;
    V4 m = (V4)((bits & 0x7fffff) | 0x3f800000);
    I4 big = m > 1.41421356f;
    m = CHOOSE(big, m * 0.5f, m);
    power = power - big;
    V4 t = (m - 1.0f) / (m + 1.0f), z = t * t;
    return real4(power) + t * (2.88539008f + z * (0.961796694f + z * (0.577078016f + z * 0.412198583f)));
}
static inline V4 exp4(V4 x) {  /* to base 2 */
    x = min4(max4(x, ALL(-126.0f)), ALL(127.0f));
    I4 n = round4(x);
    V4 f = x - real4(n);
    f = 1.0f + f * (0.693147181f + f * (0.240226507f + f * (0.0555041087f + f * (0.00961812911f + f * (0.00133335581f + f * 0.000154035304f)))));
    return f * (V4)((n + 127) << 23);
}
static inline V4 pow4(V4 a, V4 b) {
    V4 y = CHOOSE(abs4(a) > 1e-37f, exp4(b * log4(abs4(a))), TRUTH(b == 0.0f));
    I4 below = a < 0.0f;
    if (below[0] | below[1] | below[2] | below[3])
        for (int i = 0; i < 4; i++) if (below[i]) { float p = powf(a[i], b[i]); y[i] = isfinite(p) ? p : 0; }
    return y;
}
static inline V4 atan4(V4 y, V4 x) {
    V4 ax = abs4(x), ay = abs4(y), low = min4(ax, ay), high = max4(ax, ay);
    V4 t = CHOOSE(high > 0.0f, low / CHOOSE(high > 0.0f, high, ALL(1.0f)), ALL(0.0f)), z = t * t;
    t = t * (0.99997726f + z * (-0.33262347f + z * (0.19354346f + z * (-0.11643287f + z * (0.05265332f - z * 0.01191911f)))));
    t = CHOOSE(ay > ax, 1.57079633f - t, t);
    t = CHOOSE(x < 0.0f, 3.14159265f - t, t);
    return (V4)((I4)t ^ ((I4)y & WHOLE4(INT32_MIN)));
}

/* -- programs ------------------------------------------------------------------- */
#define D r[p->d]
#define A r[p->a]
#define B r[p->b]
#define TARGET (start + (p->a | (uint32_t)p->b << 16) - 1)
#define YES(v) (fabs(v) > NEARLY)
/* The steps that only compute something. ON begins a step and DONE ends it. */
#define ARITHMETIC(ON, DONE) \
    ON(MOV) D = A; DONE \
    ON(ADD) D = A + B; DONE \
    ON(SUB) D = A - B; DONE \
    ON(MUL) D = A * B; DONE \
    ON(DIV) D = B != 0 ? A / B : 0; DONE \
    ON(MOD) { int64_t by = whole(nudge(B)); D = by ? (double)(whole(nudge(A)) % by) : 0; DONE } \
    ON(BITOR) D = (double)(whole(A) | whole(B)); DONE \
    ON(BITAND) D = (double)(whole(A) & whole(B)); DONE \
    ON(BITXOR) D = (double)(whole(A) ^ whole(B)); DONE \
    ON(SHL) D = (double)((uint64_t)whole(A) << (whole(B) & 31)); DONE \
    ON(SHR) D = (double)(whole(A) >> (whole(B) & 31)); DONE \
    ON(POW) D = finite_or_zero(pow(A, B)); DONE \
    ON(NEG) D = -A; DONE \
    ON(SIN) D = sin(A); DONE \
    ON(COS) D = cos(A); DONE \
    ON(TAN) D = tan(A); DONE \
    ON(ASIN) D = finite_or_zero(asin(A)); DONE \
    ON(ACOS) D = finite_or_zero(acos(A)); DONE \
    ON(ATAN) D = atan(A); DONE \
    ON(ATAN2) D = atan2(A, B); DONE \
    ON(SQR) D = A * A; DONE \
    ON(SQRT) D = sqrt(fabs(A)); DONE \
    ON(INVSQRT) D = A != 0 ? 1 / sqrt(fabs(A)) : 0; DONE \
    ON(EXP) D = finite_or_zero(exp(A)); DONE \
    ON(LOG) D = A > 0 ? log(A) : 0; DONE \
    ON(LOG10) D = A > 0 ? log10(A) : 0; DONE \
    ON(ABS) D = fabs(A); DONE \
    ON(MIN) D = A < B ? A : B; DONE \
    ON(MAX) D = A > B ? A : B; DONE \
    ON(SIGN) D = A > 0 ? 1 : A < 0 ? -1 : 0; DONE \
    ON(RAND) { double most = floor(A); D = floor(chance() * (most > 1 ? most : 1)); DONE } \
    ON(INT) D = trunc(nudge(A)); DONE \
    ON(FLOOR) D = floor(A + fabs(A) * 1e-9); DONE \
    ON(CEIL) D = ceil(A); DONE \
    ON(SIGMOID) { double t = 1 + exp(-A * B); D = YES(t) ? 1 / t : 0; DONE } \
    ON(BNOT) D = !YES(A); DONE \
    ON(BOR) D = YES(A) || YES(B); DONE \
    ON(BAND) D = YES(A) && YES(B); DONE \
    ON(EQUAL) D = fabs(A - B) < NEARLY; DONE \
    ON(NOTEQUAL) D = !(fabs(A - B) < NEARLY); DONE \
    ON(ABOVE) D = A > B; DONE \
    ON(BELOW) D = A < B; DONE \
    ON(ATLEAST) D = A >= B; DONE \
    ON(ATMOST) D = A <= B; DONE \
    ON(RLOAD) D = S.shared[p->a]; DONE

static void run(Unit *unit, const Step *start) {
#define ENTRY(name) &&L_##name,
    static const void *const place[] = {OPERATIONS(ENTRY)};
#undef ENTRY
    double *r = unit->r;
    const Step *p = start;
    if (!start || S.work > STEPS) return;
#define ON(name) L_##name:
#define NEXT { p++; goto *place[p->op]; }
    goto *place[p->op];
    ARITHMETIC(ON, NEXT)
    ON(END) S.work += (int)(p - start); return;
    ON(JUMP)
        if (TARGET < p && (S.work += (int)(p - TARGET)) > STEPS) return;
        p = TARGET;
        NEXT
    ON(UNLESS) if (!YES(D)) p = TARGET; NEXT
    ON(WHEN)
        if (YES(D)) {
            if ((S.work += (int)(p - TARGET)) > STEPS) return;
            p = TARGET;
        }
        NEXT
    ON(COUNT) if (D >= 1) D -= 1; else p = TARGET; NEXT
    ON(LOAD) { double *c = cell(&unit->memory, A); D = c ? *c : 0; NEXT }
    ON(STORE) { double *c = cell(&unit->memory, A); if (c) *c = B; D = B; NEXT }
    ON(GLOAD) { double *c = cell(&S.memory, A); D = c ? *c : 0; NEXT }
    ON(GSTORE) { double *c = cell(&S.memory, A); if (c) *c = B; D = B; NEXT }
    ON(RSTORE) S.shared[p->a] = D; NEXT
    ON(MASK) ON(PICK) return;
#undef ON
#undef NEXT
}

/* Repeat numbers that are the same for all points. */
static void spread(Unit *u, int first, int last) {
    for (; first <= last; first++) {
        V4 value = ALL((float)u->r[first]), *to = (V4 *)u->lane[first];
        for (int i = 0; i < LANES / 4; i++) to[i] = value;
    }
}

/* Run a program for ``n`` points. Steps without the mark MANY give the same for all points and run once. */
static void run_lanes(Unit *unit, const Step *start, int n) {
    double *r = unit->r;
    const V4 *mask = (const V4 *)unit->lane[0];
    double mask_once = 0;
    int groups = (n + 3) / 4, count = groups * 4;
    if (!start || S.work > STEPS) return;
    for (const Step *p = start;; p++) {
        if (p->op == O_END) { S.work += (int)(p - start) * (groups / 4 + 1); return; }
        if (!(p->op & MANY)) {
#define ON(name) case O_##name:
            switch (p->op) {
            ARITHMETIC(ON, break;)
            case O_MASK: mask_once = D; mask = NULL; continue;
            case O_PICK: D = YES(mask_once) ? A : B; break;
            default: return;
            }
#undef ON
            V4 value = ALL((float)D), *to = (V4 *)unit->lane[p->d];
            for (int i = 0; i < groups; i++) to[i] = value;
            continue;
        }
        V4 *d = (V4 *)unit->lane[p->d];
        const V4 *a = (const V4 *)unit->lane[p->a], *b = (const V4 *)unit->lane[p->b];
        float *od = unit->lane[p->d];
        const float *oa = unit->lane[p->a], *ob = unit->lane[p->b];
        const float nearly = (float)NEARLY;
#define EACH(name, value) case O_##name: for (int i = 0; i < groups; i++) d[i] = value; break;
#define SINGLE(name, value) case O_##name: for (int i = 0; i < count; i++) { float x = oa[i], y = ob[i]; (void)y; od[i] = (float)(value); } break;
        switch (p->op & ~MANY) {
        EACH(MOV, a[i])
        EACH(ADD, a[i] + b[i])
        EACH(SUB, a[i] - b[i])
        EACH(MUL, a[i] * b[i])
        EACH(DIV, CHOOSE(b[i] != 0.0f, a[i] / CHOOSE(b[i] != 0.0f, b[i], ALL(1.0f)), ALL(0.0f)))
        EACH(POW, pow4(a[i], b[i]))
        EACH(NEG, -a[i])
        EACH(SIN, sin4(a[i]))
        EACH(COS, cos4(a[i]))
        EACH(TAN, sin4(a[i]) / (cos4(a[i]) + 1e-12f))
        EACH(ATAN, atan4(a[i], ALL(1.0f)))
        EACH(ATAN2, atan4(a[i], b[i]))
        EACH(SQR, a[i] * a[i])
        EACH(EXP, exp4(a[i] * 1.44269504f))
        EACH(ABS, abs4(a[i]))
        EACH(MIN, min4(a[i], b[i]))
        EACH(MAX, max4(a[i], b[i]))
        EACH(SIGN, TRUTH(a[i] > 0.0f) - TRUTH(a[i] < 0.0f))
        EACH(INT, real4(cut4(nudge4(a[i]))))
        EACH(FLOOR, floor4(a[i] + abs4(nudge4(a[i]) - a[i])))
        EACH(CEIL, -floor4(-a[i]))
        EACH(BNOT, TRUTH(~(abs4(a[i]) > nearly)))
        EACH(BOR, TRUTH((abs4(a[i]) > nearly) | (abs4(b[i]) > nearly)))
        EACH(BAND, TRUTH((abs4(a[i]) > nearly) & (abs4(b[i]) > nearly)))
        EACH(EQUAL, TRUTH(abs4(a[i] - b[i]) < nearly))
        EACH(NOTEQUAL, TRUTH(~(abs4(a[i] - b[i]) < nearly)))
        EACH(ABOVE, TRUTH(a[i] > b[i]))
        EACH(BELOW, TRUTH(a[i] < b[i]))
        EACH(ATLEAST, TRUTH(a[i] >= b[i]))
        EACH(ATMOST, TRUTH(a[i] <= b[i]))
        SINGLE(SQRT, sqrtf(fabsf(x)))
        SINGLE(INVSQRT, x != 0 ? 1 / sqrtf(fabsf(x)) : 0)
        SINGLE(MOD, whole(nudgef(y)) ? whole(nudgef(x)) % whole(nudgef(y)) : 0)
        SINGLE(BITOR, whole(x) | whole(y))
        SINGLE(BITAND, whole(x) & whole(y))
        SINGLE(BITXOR, whole(x) ^ whole(y))
        SINGLE(SHL, (uint64_t)whole(x) << (whole(y) & 31))
        SINGLE(SHR, whole(x) >> (whole(y) & 31))
        SINGLE(ASIN, fabsf(x) <= 1 ? asinf(x) : 0)
        SINGLE(ACOS, fabsf(x) <= 1 ? acosf(x) : 0)
        SINGLE(LOG, x > 0 ? logf(x) : 0)
        SINGLE(LOG10, x > 0 ? log10f(x) : 0)
        SINGLE(RAND, floor(chance() * (x >= 2 ? floorf(x) : 1)))
        SINGLE(SIGMOID, 1 / (1 + expf(-x * y)))
        case O_MASK: mask = d; continue;
        case O_PICK:
            if (mask) for (int i = 0; i < groups; i++) d[i] = CHOOSE(abs4(mask[i]) > nearly, a[i], b[i]);
            else for (int i = 0; i < groups; i++) d[i] = YES(mask_once) ? a[i] : b[i];
            break;
        default: return;
        }
#undef EACH
#undef SINGLE
    }
}
#undef D
#undef A
#undef B
#undef TARGET

/* Nothing in a program may point outside of its own numbers and steps. */
static int sound_steps(const Step *step, int count, int registers, int together) {
    if (count < 1 || step[count - 1].op != O_END) return 0;
    for (int i = 0; i < count; i++) {
        int op = together ? step[i].op & ~MANY : step[i].op;
        if (op >= OPS || step[i].d >= registers) return 0;
        if (op == O_JUMP || op == O_UNLESS || op == O_WHEN || op == O_COUNT) {
            uint32_t target = step[i].a | (uint32_t)step[i].b << 16;
            /* Only steps that count how often they do it may go back. */
            if (target >= (uint32_t)count || ((op == O_UNLESS || op == O_COUNT) && target <= (uint32_t)i)) return 0;
        } else if (op == O_RLOAD || op == O_RSTORE) {
            if (step[i].a >= 100) return 0;
        } else if (step[i].a >= registers || step[i].b >= registers) return 0;
    }
    return 1;
}

/* What every program may read. */
static void tell(double *r, const Preset *p, double progress) {
    r[V_time] = S.time; r[V_fps] = S.fps; r[V_frame] = p->frame; r[V_progress] = progress;
    r[V_bass] = S.level[0]; r[V_mid] = S.level[1]; r[V_treb] = S.level[2];
    r[V_bass_att] = S.level_smooth[0]; r[V_mid_att] = S.level_smooth[1]; r[V_treb_att] = S.level_smooth[2];
    r[V_meshx] = COLUMNS; r[V_meshy] = ROWS; r[V_pixelsx] = WIDTH; r[V_pixelsy] = HEIGHT;
    r[V_aspectx] = 1; r[V_aspecty] = 1 / ASPECT;
}

static void copy(double *r, const double *from, int first, int last) {
    memcpy(r + first, from + first, (last - first + 1) * sizeof(double));
}

/* -- presets --------------------------------------------------------------------- */
API void preset_close(Preset *p) {
    if (!p) return;
    for (int i = 0; i < p->units; i++) {
        Unit *u = p->unit + i;
        free(u->base); free(u->r); free(u->init); free(u->main); free(u->room);
        forget(&u->memory);
    }
    free(p->unit);
    free(p);
}

static Step *read_steps(const uint8_t **at, int count, int registers, int together, int *ok) {
    if (!count) return NULL;
    Step *steps = malloc(count * sizeof(Step));
    if (!steps) { *ok = 0; return NULL; }
    memcpy(steps, *at, count * sizeof(Step));
    *at += count * sizeof(Step);
    if (!sound_steps(steps, count, registers, together)) *ok = 0;
    return steps;
}

/* Open what presets.py has packed. Returns NULL if it is damaged. */
API Preset *preset_open(const uint8_t *data, int size) {
    const uint8_t *at = data, *end = data + size;
    int32_t head[2];
    if (size < 8) return NULL;
    memcpy(head, at, 8); at += 8;
    if (head[0] != VARIABLES || head[1] < 1 || head[1] > 64) return NULL;
    Preset *p = calloc(1, sizeof(Preset));
    if (!p) return NULL;
    p->unit = calloc(head[1], sizeof(Unit));
    int ok = p->unit != NULL;
    for (int i = 0; ok && i < head[1]; i++) {
        int32_t h[5];  /* kind, registers, first numbers, steps of the start, steps of the main program */
        if (end - at < (int)sizeof h) { ok = 0; break; }
        memcpy(h, at, sizeof h); at += sizeof h;
        int together = h[0] >= TOGETHER;
        h[0] &= TOGETHER - 1;
        if (h[0] < FRAME || h[0] > SHAPE || h[1] < h[2] || h[1] > 65535 || h[2] < VARIABLES || h[3] < 0 || h[4] < 0 ||
            h[3] > 1 << 24 || h[4] > 1 << 24 || end - at < (int64_t)h[2] * 8 + ((int64_t)h[3] + h[4]) * 8) { ok = 0; break; }
        Unit *u = p->unit + p->units++;
        u->kind = h[0]; u->registers = h[1];
        u->base = malloc(VARIABLES * sizeof(double)); u->r = calloc(h[1], sizeof(double));
        if (!u->base || !u->r) { ok = 0; break; }
        memcpy(u->r, at, h[2] * sizeof(double)); at += h[2] * sizeof(double);
        memcpy(u->base, u->r, VARIABLES * sizeof(double));
        u->init = read_steps(&at, h[3], h[1], 0, &ok);
        u->main = read_steps(&at, h[4], h[1], together, &ok);
        if (together) {
            u->room = calloc(1, h[1] * sizeof(Lane) + 16);
            if (!u->room) { ok = 0; break; }
            u->lane = (Lane *)(((uintptr_t)u->room + 15) & ~(uintptr_t)15);
        }
    }
    S.work = 0;
    if (!ok || p->unit[0].kind != FRAME) { preset_close(p); return NULL; }
    for (int i = 0; i < p->units; i++) {
        Unit *u = p->unit + i;
        if (u->kind == POINT && (!i || p->unit[i - 1].kind != WAVE)) { preset_close(p); return NULL; }
    }
    for (int i = 0; i < p->units; i++) {
        Unit *u = p->unit + i;
        tell(u->r, p, 0);
        if (i) memcpy(u->r + V_q1, p->q, sizeof p->q);
        run(u, u->init);
        if (!i) { memcpy(p->q, u->r + V_q1, sizeof p->q); p->monitor = u->r[V_monitor]; }
        memcpy(u->t, u->r + V_t1, sizeof u->t);
        if (u->lane) spread(u, 0, u->registers - 1);
    }
    return p;
}

static void run_frame(Preset *p, double progress) {
    double *r = p->unit->r;
    copy(r, p->unit->base, V_zoom, V_sy);
    copy(r, p->unit->base, V_decay, V_blur1_edge_darken);
    tell(r, p, progress);
    memcpy(r + V_q1, p->q, sizeof p->q);
    r[V_monitor] = p->monitor;
    run(p->unit, p->unit->main);
    p->monitor = r[V_monitor];
    r[V_gamma] = within(r[V_gamma], 0, 8);
    r[V_echo_zoom] = within(r[V_echo_zoom], 0.001f, 1000);
}

/* -- the grid --------------------------------------------------------------------- */
enum { BENDS = V_sy - V_zoom + 1 };

static void bend(Preset *p, double progress) {
    const double *f = p->unit->r, *base = p->unit->base;
    Unit *pixel = NULL;
    for (int i = 1; i < p->units; i++) if (p->unit[i].kind == PIXEL) pixel = p->unit + i;
    double *r = pixel ? pixel->r : NULL;
    float own[BENDS][ROW] __attribute__((aligned(16)));
    for (int k = 0; k < BENDS; k++) for (int i = 0; i < ROW; i++) own[k][i] = (float)f[V_zoom + k];
    if (pixel) {
        tell(r, p, progress);
        memcpy(r + V_q1, f + V_q1, sizeof p->q);
        if (pixel->lane) spread(pixel, 0, V_q32);
    }
    double clock = S.time * base[V_warp_speed];
    float scale = base[V_warp_scale] != 0 ? (float)(1 / base[V_warp_scale]) : 1;
    float f0 = (float)(11.68 + 4 * cos(clock * 1.413 + 10)) * scale, f1 = (float)(8.77 + 3 * cos(clock * 1.113 + 7)) * scale;
    float f2 = (float)(10.54 + 3 * cos(clock * 1.233 + 3)) * scale, f3 = (float)(11.49 + 4 * cos(clock * 0.933 + 5)) * scale;
    float c0 = (float)fmod(clock * 0.333, 2 * PI), c1 = (float)fmod(clock * 0.375, 2 * PI);
    float c2 = (float)fmod(clock * 0.753, 2 * PI), c3 = (float)fmod(clock * 0.825, 2 * PI);
    const V4 *gx = (const V4 *)S.gx;
    for (int row = 0; row <= ROWS; row++) {
        float gy = row * 2.0f / ROWS - 1;
        const float *m[BENDS];
        for (int k = 0; k < BENDS; k++) m[k] = own[k];
        if (pixel && pixel->lane) {
            memcpy(r + V_zoom, f + V_zoom, sizeof(double) * BENDS);
            spread(pixel, V_zoom, V_sy);
            r[V_y] = gy * -0.5 * ASPECT + 0.5;
            spread(pixel, V_y, V_y);
            for (int i = 0; i < ROW; i++) pixel->lane[V_x][i] = S.gx[i] * 0.5f + 0.5f;
            memcpy(pixel->lane[V_rad], S.rad[row], sizeof S.rad[row]);
            memcpy(pixel->lane[V_ang], S.ang[row], sizeof S.ang[row]);
            run_lanes(pixel, pixel->main, COLUMNS + 1);
            for (int k = 0; k < BENDS; k++) m[k] = pixel->lane[V_zoom + k];
        } else if (pixel) {
            for (int i = 0; i <= COLUMNS; i++) {
                r[V_x] = S.gx[i] * 0.5 + 0.5; r[V_y] = gy * -0.5 * ASPECT + 0.5;
                r[V_rad] = S.rad[row][i]; r[V_ang] = S.ang[row][i];
                memcpy(r + V_zoom, f + V_zoom, sizeof(double) * BENDS);
                run(pixel, pixel->main);
                for (int k = 0; k < BENDS; k++) own[k][i] = (float)r[V_zoom + k];
            }
        }
        const V4 *zoom = (const V4 *)m[0], *zoomexp = (const V4 *)m[1], *rot = (const V4 *)m[2], *warp = (const V4 *)m[3];
        const V4 *cx = (const V4 *)m[4], *cy = (const V4 *)m[5], *dx = (const V4 *)m[6], *dy = (const V4 *)m[7];
        const V4 *sx = (const V4 *)m[8], *sy = (const V4 *)m[9], *rad = (const V4 *)S.rad[row];
        float us[ROW] __attribute__((aligned(16))), vs[ROW] __attribute__((aligned(16)));
        for (int i = 0; i < ROW / 4; i++) {
            V4 z = pow4(zoom[i], pow4(zoomexp[i], rad[i] * 2.0f - 1.0f)), one = ALL(1.0f), w = warp[i] * 0.0035f;
            V4 half = 0.5f / CHOOSE(z > 0.0001f, z, ALL(0.0001f)), x = gx[i];
            V4 u = (x * half + 0.5f - cx[i]) / CHOOSE(sx[i] != 0.0f, sx[i], one) + cx[i];
            V4 v = (-gy * (float)ASPECT * half + 0.5f - cy[i]) / CHOOSE(sy[i] != 0.0f, sy[i], one) + cy[i];
            u = u + w * (sin4(c0 + x * f0 - gy * f3) + cos4(c2 - x * f1 + gy * f2)) - cx[i];
            v = v + w * (cos4(c1 - x * f2 - gy * f1) + sin4(c3 + x * f0 + gy * f3)) - cy[i];
            V4 c = cos4(rot[i]), s = sin4(rot[i]);
            V4 to_u = u * c - v * s + cx[i] - dx[i], to_v = (u * s + v * c + cy[i] - dy[i] - 0.5f) / (float)ASPECT + 0.5f;
            ((V4 *)us)[i] = CHOOSE(abs4(to_u) < 100.0f, to_u, ALL(0.5f));
            ((V4 *)vs)[i] = CHOOSE(abs4(to_v) < 100.0f, to_v, ALL(0.5f));
        }
        memcpy(p->u + row * (COLUMNS + 1), us, sizeof(float) * (COLUMNS + 1));
        memcpy(p->v + row * (COLUMNS + 1), vs, sizeof(float) * (COLUMNS + 1));
    }
}

/* -- drawing ------------------------------------------------------------------------ */
/* Quads without an image carry in u half the width of a line, negative for added light,
   and in v the distance from its middle. A filled area has v = 0. */
static Quad *place(Paper *out, int count, int textured) {
    if (out->used + count > out->room) return NULL;
    Draw *last = out->count ? out->draws + out->count - 1 : NULL;
    if (!last || last->textured != textured) {
        if (out->count == out->most) return NULL;
        last = out->draws + out->count++;
        last->first = out->used; last->count = 0; last->textured = textured;
    }
    last->count += count;
    out->used += count;
    return out->quads + out->used - count;
}

/* Every change between quads with and without an image costs the Raspberry Pi time. If there are many, all quads
   become one draw, and those with an image are recognized by a u that is 64 or 128 higher. */
static void unite(Paper *out) {
    if (out->count <= 8) return;
    for (Draw *d = out->draws; d < out->draws + out->count; d++)
        for (int i = 0; d->textured && i < d->count; i++)
            for (int j = 0; j < 4; j++) {
                float *u = &out->quads[d->first + i].corner[j].u;
                *u = within(*u, -30, 30) + 64.0f * d->textured;
            }
    out->draws->first = 0; out->draws->count = out->used; out->draws->textured = 3;
    out->count = 1;
}

static void put(Corner *c, float x, float y, float u, float v, uint32_t color) {
    c->x = x; c->y = y; c->u = u; c->v = v;
    memcpy(c->color, &color, 4);
}

static float across(double x) { return within((x + 1) * (WIDTH / 2), -4 * WIDTH, 5 * WIDTH); }
static float down(double y) { return within((y + 1) * (HEIGHT / 2), -4 * HEIGHT, 5 * HEIGHT); }

/* A line through points in pixels. Neighbors share their corners, so that nothing overlaps at the joints. */
static void line(Paper *out, const float *x, const float *y, const uint32_t *color, int many, int n, float half, int adding) {
    float px = 0, py = 0, nx = 0, ny = 0, wide = half + 0.5f, u = adding ? -half : half;
    int last = -1;
    for (int i = 0; i + 1 < n; i++) {
        int j = i + 1;
        float dx = x[j] - x[i], dy = y[j] - y[i], length = sqrtf(dx * dx + dy * dy);
        while (length < 1.2f && j + 1 < n) {  /* leave out what is smaller than a pixel */
            j++;
            dx = x[j] - x[i]; dy = y[j] - y[i]; length = sqrtf(dx * dx + dy * dy);
        }
        float mx, my, ax, ay;
        if (length < 0.01f) { mx = wide; my = 0; } else { mx = -dy / length * wide; my = dx / length * wide; }
        Quad *q = place(out, 1, 0);
        if (!q) return;
        ax = mx; ay = my;
        if (last >= 0) {
            float bend_x = nx + mx, bend_y = ny + my, size = bend_x * bend_x + bend_y * bend_y;
            if (size > wide * wide * 1.6f) {  /* a gentle bend: both ends meet on the middle line */
                float k = 2 * wide * wide / size;
                ax = bend_x * k; ay = bend_y * k;
                Quad *before = q - 1;
                before->corner[1].x = px + ax; before->corner[1].y = py + ay;
                before->corner[3].x = px - ax; before->corner[3].y = py - ay;
            }
        }
        uint32_t from = color[many ? i : 0], to = color[many ? j : 0];
        put(q->corner, x[i] + ax, y[i] + ay, u, wide, from);
        put(q->corner + 1, x[j] + mx, y[j] + my, u, wide, to);
        put(q->corner + 2, x[i] - ax, y[i] - ay, u, -wide, from);
        put(q->corner + 3, x[j] - mx, y[j] - my, u, -wide, to);
        px = x[j]; py = y[j]; nx = mx; ny = my;
        last = i;
        i = j - 1;
    }
}

static void dots(Paper *out, const float *x, const float *y, const uint32_t *color, int many, int n, float half, int adding) {
    Quad *q = place(out, n, 0);
    float u = adding ? -1.0f : 1.0f;
    if (!q) return;
    for (int i = 0; i < n; i++, q++) {
        uint32_t c = color[many ? i : 0];
        put(q->corner, x[i] - half, y[i] - half, u, 0, c); put(q->corner + 1, x[i] + half, y[i] - half, u, 0, c);
        put(q->corner + 2, x[i] - half, y[i] + half, u, 0, c); put(q->corner + 3, x[i] + half, y[i] + half, u, 0, c);
    }
}

/* Double the points of a line, on a curve through them. */
static int round_off(const float *in, int n, float *out) {
    int j = 0;
    for (int i = 0; i < n - 1; i++) {
        float before = in[i ? i - 1 : 0], after = in[i + 2 < n ? i + 2 : n - 1];
        out[j++] = in[i];
        out[j++] = (-0.15f * before + 1.15f * in[i] + 1.15f * in[i + 1] - 0.15f * after) * 0.5f;
    }
    if (n) out[j++] = in[n - 1];
    return j;
}

/* One polygon. Returns 0 if there is no room for more. */
static int place_shape(Paper *out, const double *r) {
    int sides = (int)within(r[V_sides], 3, 100), textured = whole(r[V_textured]) != 0, adding = whole(r[V_additive]) != 0;
    uint8_t inner = rolled(r[V_a]), outer = rolled(r[V_a2]), border = r[V_border_a] > 0 ? rolled(r[V_border_a]) : 0;
    if (!inner && !outer && !border) return 1;
    float radius = within(fabs(r[V_rad]), 0, 20) * (HEIGHT / 2);
    int enough = 6 + (int)(2.6f * sqrtf(radius));  /* more corners than anybody can tell apart */
    if (sides > enough && sides > 8) sides = enough;
    float cx = across(r[V_x] * 2 - 1), cy = down(1 - r[V_y] * 2);
    float reach = radius + 2;
    if (cx + reach < 0 || cx - reach > WIDTH || cy + reach < 0 || cy - reach > HEIGHT) return 1;
    float x[102], y[102], u[102], v[102], sign = r[V_rad] < 0 ? -1.0f : 1.0f;
    double angle = r[V_ang] + PI / 4, tex_angle = r[V_tex_ang] + PI / 4, step = 2 * PI / sides;
    double zoom = r[V_tex_zoom] != 0 ? 0.5 / r[V_tex_zoom] : 0.5;
    double c = cos(angle), s = sin(angle), tc = cos(tex_angle), ts = sin(tex_angle), cs = cos(step), ss = sin(step);
    for (int i = 0; i < sides; i++) {
        x[i] = cx + sign * radius * (float)c; y[i] = cy + sign * radius * (float)s;
        u[i] = (float)(0.5 + tc * zoom * ASPECT); v[i] = (float)(0.5 + ts * zoom);
        double next = c * cs - s * ss; s = s * cs + c * ss; c = next;
        next = tc * cs - ts * ss; ts = ts * cs + tc * ss; tc = next;
    }
    x[sides] = x[0]; y[sides] = y[0]; u[sides] = u[0]; v[sides] = v[0];
    if (inner || outer) {
        float covers = 0.5f * sides * radius * radius * (float)ss / (WIDTH * HEIGHT);
        out->area += covers < 1 ? covers : 1;
        if (out->area > out->area_limit) return 0;
        uint32_t middle = pack(rolled(r[V_r]), rolled(r[V_g]), rolled(r[V_b]), inner);
        uint32_t edge = pack(rolled(r[V_r2]), rolled(r[V_g2]), rolled(r[V_b2]), outer);
        Quad *q = place(out, (sides + 1) / 2, textured ? 1 + adding : 0);
        if (!q) return 0;
        for (int i = 0; i < sides; i += 2, q++) {  /* each quad is two slices */
            int j = i + 1, k = i + 2 <= sides ? i + 2 : sides;
            float flat = adding ? -1.0f : 1.0f;
            put(q->corner, x[i], y[i], textured ? u[i] : flat, textured ? v[i] : 0, edge);
            put(q->corner + 1, cx, cy, textured ? 0.5f : flat, textured ? 0.5f : 0, middle);
            put(q->corner + 2, x[j], y[j], textured ? u[j] : flat, textured ? v[j] : 0, edge);
            put(q->corner + 3, x[k], y[k], textured ? u[k] : flat, textured ? v[k] : 0, edge);
        }
    }
    if (border) {
        uint32_t color = pack(rolled(r[V_border_r]), rolled(r[V_border_g]), rolled(r[V_border_b]), border);
        line(out, x, y, &color, 0, sides + 1, whole(r[V_thick]) ? THICK : THIN, adding);
    }
    return 1;
}

/* What the program of a shape finds for every copy. */
static void begin_shape(Unit *u, const Preset *p, int instances, double progress) {
    copy(u->r, u->base, V_x, V_ang);
    copy(u->r, u->base, V_r, V_tex_zoom);
    tell(u->r, p, progress);
    memcpy(u->r + V_q1, p->unit->r + V_q1, sizeof p->q);
    memcpy(u->r + V_t1, u->t, sizeof u->t);
    u->r[V_num_inst] = instances;
}

static void draw_shape(Paper *out, Unit *u, const Preset *p, double progress) {
    int instances = (int)within(u->base[V_num_inst], 1, 1024);
    if (!u->lane) {
        for (int i = 0; i < instances; i++) {
            begin_shape(u, p, instances, progress);
            u->r[V_instance] = i;
            run(u, u->main);
            if (!place_shape(out, u->r)) return;
        }
        return;
    }
    for (int first = 0; first < instances; first += LANES) {
        int n = instances - first < LANES ? instances - first : LANES;
        double one[VARIABLES];
        begin_shape(u, p, instances, progress);
        spread(u, 0, V_tex_zoom);
        for (int i = 0; i < LANES; i++) u->lane[V_instance][i] = (float)(first + i);
        run_lanes(u, u->main, n);
        for (int i = 0; i < n; i++) {
            for (int k = V_x; k <= V_ang; k++) one[k] = u->lane[k][i];
            for (int k = V_r; k <= V_tex_zoom; k++) one[k] = u->lane[k][i];
            if (!place_shape(out, one)) return;
        }
    }
}

static void draw_custom_wave(Paper *out, Unit *wave, Unit *point, const Preset *p, double progress) {
    double *w = wave->r, *r = point->r;
    const double *base = wave->base;
    int spectrum = base[V_spectrum] != 0, usual = spectrum ? SPECTRUM : SHOWN, sep = (int)within(base[V_sep], 0, 256);
    copy(w, base, V_samples, V_a);
    tell(w, p, progress);
    memcpy(w + V_q1, p->unit->r + V_q1, sizeof p->q);
    memcpy(w + V_t1, wave->t, sizeof wave->t);
    run(wave, wave->main);

    int n = (int)within(w[V_samples], 0, SPECTRUM), as_dots = base[V_dots] != 0;
    if (n < (as_dots ? 1 : 2)) return;
    float data[2][SPECTRUM];
    float size = (float)((spectrum ? 0.15 : 0.004) * base[V_scaling] * p->unit->base[V_wave_scale]);
    float keep = sqrtf(within(base[V_smoothing] * 0.98, 0, 0.999f)), take = 1 - keep;
    float stride = spectrum ? (usual - sep) / (float)n : 1;
    for (int ch = 0; ch < 2; ch++) {
        const float *from = spectrum ? S.spectrum[ch] : S.wave[ch];
        int first = spectrum ? 0 : (usual - n) / 2 + (ch ? sep / 2 : -(sep / 2));
        for (int i = 0; i < n; i++) {
            int at = first + (int)(i * stride);
            float value = from[at < 0 ? 0 : at < usual ? at : usual - 1];
            data[ch][i] = i ? value * take + data[ch][i - 1] * keep : value;
        }
        for (int i = n - 2; i >= 0; i--) data[ch][i] = data[ch][i] * take + data[ch][i + 1] * keep;
    }
    tell(r, p, progress);
    memcpy(r + V_q1, w + V_q1, sizeof p->q);
    memcpy(r + V_t1, w + V_t1, sizeof wave->t);
    float x[MOST / 2], y[MOST / 2], fine_x[MOST], fine_y[MOST];
    uint32_t color[MOST / 2], fine_color[MOST];
    if (point->lane) {
        spread(point, 0, V_t8);
        for (int first = 0; first < n; first += LANES) {
            int many = n - first < LANES ? n - first : LANES;
            Lane *lane = point->lane;
            copy(r, w, V_r, V_a);
            spread(point, V_r, V_a);
            for (int i = 0; i < many; i++) {
                float a = data[0][first + i] * size, b = data[1][first + i] * size;
                lane[V_sample][i] = n > 1 ? (first + i) / (float)(n - 1) : 0;
                lane[V_value1][i] = a; lane[V_value2][i] = b;
                lane[V_x][i] = 0.5f + a; lane[V_y][i] = 0.5f + b;
            }
            run_lanes(point, point->main, many);
            for (int i = 0; i < many; i++) {
                x[first + i] = across(lane[V_x][i] * 2 - 1); y[first + i] = down((1 - lane[V_y][i] * 2) / ASPECT);
                color[first + i] = pack(rolled(lane[V_r][i]), rolled(lane[V_g][i]), rolled(lane[V_b][i]), rolled(lane[V_a][i]));
            }
        }
    } else for (int i = 0; i < n; i++) {
        double a = data[0][i] * size, b = data[1][i] * size;
        r[V_sample] = n > 1 ? i / (double)(n - 1) : 0;
        r[V_value1] = a; r[V_value2] = b;
        r[V_x] = 0.5 + a; r[V_y] = 0.5 + b;
        copy(r, w, V_r, V_a);
        run(point, point->main);
        x[i] = across(r[V_x] * 2 - 1); y[i] = down((1 - r[V_y] * 2) / ASPECT);
        color[i] = pack(rolled(r[V_r]), rolled(r[V_g]), rolled(r[V_b]), rolled(r[V_a]));
    }
    float half = base[V_thick] != 0 ? THICK : as_dots ? 1.2f : THIN;
    if (as_dots) { dots(out, x, y, color, 1, n, half, base[V_additive] != 0); return; }
    int fine = round_off(x, n, fine_x);
    round_off(y, n, fine_y);
    for (int i = 0; i < fine; i++) fine_color[i] = color[i / 2];
    line(out, fine_x, fine_y, fine_color, 1, fine, half, base[V_additive] != 0);
}

/* One of the eight waves that every preset has. Returns the number of points and where the line has a gap. */
static int classic_wave(const double *r, int mode, float *x, float *y, int *gap, double *opacity) {
    const float *left = S.tone[0], *right = S.tone[1];
    double alpha = r[V_wave_a], mystery = r[V_wave_mystery], time = S.time;
    float at_x = (float)(r[V_wave_x] * 2 - 1), at_y = (float)(r[V_wave_y] * 2 - 1);
    int n = SHOWN, first = 0;
    *gap = 0;
    if ((mode == 0 || mode == 1 || mode == 4) && (mystery < -1 || mystery > 1)) {
        mystery = mystery * 0.5 + 0.5;
        mystery = fabs(mystery - floor(mystery)) * 2 - 1;
    }
    float extra = (float)mystery;
    switch (mode) {
    case 0:
        n /= 2; first = (SHOWN - n) / 2;
        for (int i = 0; i < n; i++) {
            float rad = 0.5f + 0.4f * right[i + first] + extra, ang = i / (float)(n - 1) * 6.28f + (float)fmod(time * 0.2, 2 * PI);
            if (i < n / 10) {
                float mix = 0.5f - 0.5f * cosf(i / (n * 0.1f) * 3.1416f);
                rad = (0.5f + 0.4f * right[i + n + first] + extra) * (1 - mix) + rad * mix;
            }
            x[i] = rad * cosf(ang) * ASPECT + at_x; y[i] = rad * sinf(ang) + at_y;
        }
        x[n] = x[0]; y[n] = y[0];
        n++;
        break;
    case 1:
        alpha *= 1.25; n /= 2;
        for (int i = 0; i < n; i++) {
            float rad = 0.53f + 0.43f * right[i] + extra, ang = left[i + 32] * 1.57f + (float)fmod(time * 2.3, 2 * PI);
            x[i] = rad * cosf(ang) * ASPECT + at_x; y[i] = rad * sinf(ang) + at_y;
        }
        break;
    case 2: case 3:
        alpha = mode == 2 ? alpha * 0.11 : 0.22 * 1.3 * S.level[2] * S.level[2];
        for (int i = 0; i < n; i++) { x[i] = right[i] * ASPECT + at_x; y[i] = left[i + 32] + at_y; }
        break;
    case 4: {
        float w1 = 0.45f + 0.5f * (extra * 0.5f + 0.5f), w2 = 1 - w1;
        n = 341; first = (SHOWN - n) / 2;
        for (int i = 0; i < n; i++) {
            x[i] = -1 + 2 * (i / (float)n) + at_x + right[i + 25 + first] * 0.44f;
            y[i] = left[i + first] * 0.47f + at_y;
            if (i > 1) {
                x[i] = x[i] * w2 + w1 * (x[i - 1] * 2 - x[i - 2]);
                y[i] = y[i] * w2 + w1 * (y[i - 1] * 2 - y[i - 2]);
            }
        }
        break;
    }
    case 5: {
        float c = (float)cos(time * 0.3), s = (float)sin(time * 0.3);
        alpha *= 0.11;
        for (int i = 0; i < n; i++) {
            float a = right[i] * left[i + 32] + left[i] * right[i + 32], b = right[i] * right[i] - left[i + 32] * left[i + 32];
            x[i] = (a * c - b * s) * ASPECT + at_x; y[i] = a * s + b * c + at_y;
        }
        break;
    }
    default: {
        n /= 2; first = (SHOWN - n) / 2;
        float ang = 1.57f * extra, dx = cosf(ang), dy = sinf(ang), ex[2], ey[2];
        for (int i = 0; i < 2; i++) {
            float way = i ? 3.0f : -3.0f;
            ex[i] = at_x * cosf(ang + 1.57f) + dx * way; ey[i] = at_x * sinf(ang + 1.57f) + dy * way;
        }
        for (int i = 0; i < 2; i++) {  /* cut at the edges of the picture */
            float *axis[2] = {ex, ey};
            for (int k = 0; k < 4; k++) {
                float *e = axis[k / 2], edge = k % 2 ? -1.1f : 1.1f;
                if (k % 2 ? e[i] < edge : e[i] > edge) {
                    float t = e[i] != e[1 - i] ? (edge - e[1 - i]) / (e[i] - e[1 - i]) : 0;
                    float to_x = ex[1 - i] + (ex[i] - ex[1 - i]) * t, to_y = ey[1 - i] + (ey[i] - ey[1 - i]) * t;
                    ex[i] = to_x; ey[i] = to_y;
                }
            }
        }
        dx = (ex[1] - ex[0]) / n; dy = (ey[1] - ey[0]) / n;
        float ang2 = atan2f(dy, dx), side_x = cosf(ang2 + 1.57f), side_y = sinf(ang2 + 1.57f);
        float apart = mode == 7 ? (at_y * 0.5f + 0.5f) * (at_y * 0.5f + 0.5f) : 0;
        for (int i = 0; i < n; i++) {
            float shift = 0.25f * left[i + first] + apart;
            x[i] = ex[0] + dx * i + side_x * shift; y[i] = ey[0] + dy * i + side_y * shift;
            if (mode == 7) {
                shift = 0.25f * right[i + first] - apart;
                x[i + n] = ex[0] + dx * i + side_x * shift; y[i + n] = ey[0] + dy * i + side_y * shift;
            }
        }
        if (mode == 7) { *gap = n; n *= 2; }
    }
    }
    *opacity = alpha;
    return n;
}

static double by_volume(const double *base, double alpha) {
    if (base[V_wave_by_volume] != 0) {
        double low = base[V_wave_volume_low], range = base[V_wave_volume_high] - low;
        alpha *= range != 0 ? ((S.level[0] + S.level[1] + S.level[2]) * 0.333 - low) / range : 0;
    }
    return within(alpha, 0, 1);
}

static int wave_kind(double mode) { return (int)(((whole(mode) % 8) + 8) % 8); }

static void draw_wave(Paper *out, const Preset *p) {
    static float x[MOST], y[MOST], fine_x[2 * MOST], fine_y[2 * MOST];
    const double *r = p->unit->r;
    int mode = wave_kind(r[V_wave_mode]), gap = 0, dotted = r[V_wave_usedots] != 0;
    double alpha;
    int n = classic_wave(r, mode, x, y, &gap, &alpha);
    alpha = by_volume(p->unit->base, alpha);
    if (alpha < 0.004) return;
    float red = within(r[V_wave_r], 0, 1), green = within(r[V_wave_g], 0, 1), blue = within(r[V_wave_b], 0, 1);
    float most = red > green ? red : green;
    if (blue > most) most = blue;
    if (r[V_wave_brighten] != 0 && most > 0.01f) { red /= most; green /= most; blue /= most; }
    uint32_t color = pack(capped(red), capped(green), capped(blue), capped(alpha));
    for (int i = 0; i < n; i++) { x[i] = across(x[i]); y[i] = down(-y[i]); }
    if (gap >= n) gap = 0;
    for (int part = 0; part < (gap ? 2 : 1); part++) {
        int first = part ? gap : 0, count = part ? n - gap : gap ? gap : n;
        int fine = round_off(x + first, count, fine_x);
        round_off(y + first, count, fine_y);
        if (dotted) dots(out, fine_x, fine_y, &color, 0, fine, 1.2f, r[V_wave_additive] != 0);
        else line(out, fine_x, fine_y, &color, 0, fine, r[V_wave_thick] != 0 ? THICK : THIN, r[V_wave_additive] != 0);
    }
}

static void draw_motion(Paper *out, const Preset *p, const double *r) {
    if (r[V_mv_a] < 0.001) return;
    float many_x = within(r[V_mv_x], 0, 64), many_y = within(r[V_mv_y], 0, 48);
    int nx = (int)many_x, ny = (int)many_y;
    uint32_t color = pack(capped(r[V_mv_r]), capped(r[V_mv_g]), capped(r[V_mv_b]), capped(r[V_mv_a]));
    const float shortest = 1 / WIDTH;
    for (int j = 0; j < ny; j++) {
        float fy = (j + 0.25f) / (many_y + 0.25f - 1) - (float)r[V_mv_dy];
        if (!(fy > 0.0001f && fy < 0.9999f)) continue;
        for (int i = 0; i < nx; i++) {
            float fx = (i + 0.25f) / (many_x + 0.25f - 1) + (float)r[V_mv_dx];
            if (!(fx > 0.0001f && fx < 0.9999f)) continue;
            int gx = (int)(fx * COLUMNS), gy = (int)(fy * ROWS), at = gy * (COLUMNS + 1) + gx;
            float tx = fx * COLUMNS - gx, ty = fy * ROWS - gy;
            float u = (p->u[at] * (1 - tx) + p->u[at + 1] * tx) * (1 - ty) + (p->u[at + COLUMNS + 1] * (1 - tx) + p->u[at + COLUMNS + 2] * tx) * ty;
            float v = (p->v[at] * (1 - tx) + p->v[at + 1] * tx) * (1 - ty) + (p->v[at + COLUMNS + 1] * (1 - tx) + p->v[at + COLUMNS + 2] * tx) * ty;
            float dx = (u - fx) * (float)r[V_mv_l], dy = (1 - v - fy) * (float)r[V_mv_l], length = sqrtf(dx * dx + dy * dy);
            if (length < 1e-8f) dx = dy = shortest;
            else if (length < shortest) { dx *= shortest / length; dy *= shortest / length; }
            float x[2] = {fx * WIDTH, within((fx + dx) * WIDTH, -WIDTH, 2 * WIDTH)};
            float y[2] = {fy * HEIGHT, within((fy + dy) * HEIGHT, -HEIGHT, 2 * HEIGHT)};
            line(out, x, y, &color, 0, 2, THIN, 0);
        }
    }
}

static void fill(Paper *out, float x0, float y0, float x1, float y1, uint32_t color) {
    Quad *q = x1 > x0 && y1 > y0 ? place(out, 1, 0) : NULL;
    if (!q) return;
    put(q->corner, x0, y0, 1, 0, color); put(q->corner + 1, x1, y0, 1, 0, color);
    put(q->corner + 2, x0, y1, 1, 0, color); put(q->corner + 3, x1, y1, 1, 0, color);
}

static void draw_frame(Paper *out, const double *r) {
    if (r[V_darken_center] != 0) {
        float cx = WIDTH / 2, cy = HEIGHT / 2, s = 0.05f * HEIGHT / 2;
        uint32_t middle = pack(0, 0, 0, 24), edge = 0;
        Quad *q = place(out, 2, 0);
        for (int i = 0; q && i < 2; i++, q++) {
            float side = i ? s : -s;
            put(q->corner, cx - side, cy, 1, 0, edge); put(q->corner + 1, cx, cy, 1, 0, middle);
            put(q->corner + 2, cx, cy + side, 1, 0, edge); put(q->corner + 3, cx + side, cy, 1, 0, edge);
        }
    }
    float start = 0;
    for (int i = 0; i < 2; i++) {
        const double *c = r + (i ? V_ib_size : V_ob_size);
        float end = start + within(c[0], 0, 1), sx = start * WIDTH / 2, sy = start * HEIGHT / 2, ex = end * WIDTH / 2, ey = end * HEIGHT / 2;
        if (c[4] > 0.001) {
            uint32_t color = pack(capped(c[1]), capped(c[2]), capped(c[3]), capped(c[4]));
            fill(out, sx, sy, WIDTH - sx, ey, color); fill(out, sx, HEIGHT - ey, WIDTH - sx, HEIGHT - sy, color);
            fill(out, sx, ey, ex, HEIGHT - ey, color); fill(out, WIDTH - ex, ey, WIDTH - sx, HEIGHT - ey, color);
        }
        start = end;
    }
}

static void draw_units(Paper *out, Preset *p, int kind, double progress) {
    for (int i = 1; i < p->units; i++) {
        Unit *u = p->unit + i;
        if (u->kind != kind) continue;
        if (kind == SHAPE) draw_shape(out, u, p, progress);
        else if (i + 1 < p->units && p->unit[i + 1].kind == POINT) draw_custom_wave(out, u, u + 1, p, progress);
    }
}

/* -- sound --------------------------------------------------------------------------- */
static void transform(float *re, float *im) {
    for (int i = 1, j = 0; i < WINDOW; i++) {
        int bit = WINDOW >> 1;
        for (; j & bit; bit >>= 1) j ^= bit;
        j ^= bit;
        if (i < j) {
            float t = re[i]; re[i] = re[j]; re[j] = t;
            t = im[i]; im[i] = im[j]; im[j] = t;
        }
    }
    for (int size = 2; size <= WINDOW; size <<= 1) {
        double angle = -2 * PI / size, step_c = cos(angle), step_s = sin(angle), c = 1, s = 0;
        for (int k = 0; k < size / 2; k++) {
            float wr = (float)c, wi = (float)s;
            for (int i = k; i < WINDOW; i += size) {
                int j = i + size / 2;
                float tr = wr * re[j] - wi * im[j], ti = wr * im[j] + wi * re[j];
                re[j] = re[i] - tr; im[j] = im[i] - ti;
                re[i] += tr; im[i] += ti;
            }
            double next = c * step_c - s * step_s; s = s * step_c + c * step_s; c = next;
        }
    }
}

/* The part of ``sound`` that does not move the air, for both sides. */
static void offset(const int16_t *sound, double middle[2]) {
    int64_t sum[2] = {0, 0};
    for (int i = 0; i < WINDOW; i++) { sum[0] += sound[i * 2]; sum[1] += sound[i * 2 + 1]; }
    middle[0] = (double)sum[0] / WINDOW; middle[1] = (double)sum[1] / WINDOW;
}

/* How loud the louder side of 1024 moments of sound is, from 0 to 1. Each moment is a number for left and one for right. */
API double loudness(const int16_t *sound) {
    double middle[2], power[2] = {0, 0};
    offset(sound, middle);
    for (int i = 0; i < WINDOW * 2; i++) { double v = sound[i] - middle[i & 1]; power[i & 1] += v * v; }
    return sqrt((power[0] > power[1] ? power[0] : power[1]) / WINDOW) / 32768;
}

/* A level that swings ``extra`` times as far around 1. */
static double swing(double level, double extra) { return extra == 1 ? level : fmax(0, 1 + (level - 1) * extra); }

/* Listen to the newest 1024 moments, 44100 of which are a second. ``gain`` brings the sound of this room to a range of
 * about -128 to 128. The more of it a room needs, the more of what is heard is only noise. ``extra`` makes the show
 * react more strongly than that: the wave is larger, and the levels swing further around 1. */
API void hear(const int16_t *sound, double gain, double extra, double fps) {
    float left[WINDOW], right[WINDOW];
    double middle[2];
    offset(sound, middle);
    for (int i = 0; i < WINDOW; i++) {
        left[i] = within((sound[i * 2] - middle[0]) * gain * extra / 32768, -128, 127);
        right[i] = within((sound[i * 2 + 1] - middle[1]) * gain * extra / 32768, -128, 127);
    }
    static float window[WINDOW], short_window[SAMPLES], boost[SPECTRUM];
    float re[WINDOW], im[WINDOW];
    const float *side[2] = {left, right};
    if (window[WINDOW / 2] == 0) {
        for (int i = 0; i < WINDOW; i++) window[i] = (float)(0.5 - 0.5 * cos(2 * PI * i / WINDOW));
        for (int i = 0; i < SAMPLES; i++) short_window[i] = (float)(0.5 - 0.5 * cos(2 * PI * i / SAMPLES));
        for (int i = 0; i < SPECTRUM; i++) boost[i] = -0.02f * logf((SPECTRUM - i) / (float)SPECTRUM);
    }
    for (int ch = 0; ch < 2; ch++) memcpy(S.wave[ch], side[ch] + WINDOW - SAMPLES, sizeof S.wave[ch]);
    /* The spectrum of both sides for the presets, in one go: left as real numbers, right as imaginary ones. */
    memset(re, 0, sizeof re); memset(im, 0, sizeof im);
    for (int i = 0; i < SAMPLES; i++) {
        re[i] = 0.5f * (S.wave[0][i] + S.wave[0][i ? i - 1 : 0]) * short_window[i];
        im[i] = 0.5f * (S.wave[1][i] + S.wave[1][i ? i - 1 : 0]) * short_window[i];
    }
    transform(re, im);
    for (int i = 0; i < SPECTRUM; i++) {
        int j = (WINDOW - i) % WINDOW;
        float ar = 0.5f * (re[i] + re[j]), ai = 0.5f * (im[i] - im[j]), br = 0.5f * (im[i] + im[j]), bi = 0.5f * (re[j] - re[i]);
        S.spectrum[0][i] = boost[i] * sqrtf(ar * ar + ai * ai);
        S.spectrum[1][i] = boost[i] * sqrtf(br * br + bi * bi);
    }
    /* Bass, middle and treble: up to 280 Hz, 2800 Hz and 11000 Hz. */
    static const int from[4] = {1, 7, 66, 256};
    for (int i = 0; i < WINDOW; i++) { re[i] = 0.5f * (left[i] + right[i]) * window[i]; im[i] = 0; }
    transform(re, im);
    double slow = pow(S.heard < 50 ? 0.9 : 0.992, 30 / fps);
    /* About what the microphone of a webcam hears in a quiet room. */
    double quiet[3] = {4 * gain, 14 * gain, 9 * gain};
    for (int band = 0; band < 3; band++) {
        double sum = 0;
        for (int i = from[band]; i < from[band + 1]; i++) sum += sqrtf(re[i] * re[i] + im[i] * im[i]);
        double rate = pow(sum > S.smooth[band] ? 0.2 : 0.5, 30 / fps);
        S.now[band] = sum;
        S.smooth[band] = S.smooth[band] * rate + sum * (1 - rate);
        S.usual[band] = S.usual[band] * slow + sum * (1 - slow);
        /* All levels are about 1 on average, however loud the music. Without sound they rest at 1. */
        S.level[band] = swing((sum + quiet[band]) / (S.usual[band] + quiet[band]), extra);
        S.level_smooth[band] = swing((S.smooth[band] + quiet[band]) / (S.usual[band] + quiet[band]), extra);
    }
    S.heard++;
}

/* How much bass, middle and treble there is now, compared with what is usual: about 1 on average. */
API void levels(double *out) { for (int i = 0; i < 3; i++) out[i] = S.level[i]; }

/* The wave as the built-in waves show it: scaled and smoothed as the preset wants it. */
static void smooth_wave(const Preset *p) {
    double scale = p->unit->base[V_wave_scale], keep = p->unit->base[V_wave_smoothing];
    float size = (float)(scale / 128), take = size * (1 - (float)keep), hold = (float)keep;
    for (int ch = 0; ch < 2; ch++) {
        S.tone[ch][0] = S.wave[ch][0] * size;
        for (int i = 1; i < SAMPLES; i++) S.tone[ch][i] = S.wave[ch][i] * take + S.tone[ch][i - 1] * hold;
    }
}

/* -- the interface ---------------------------------------------------------------------- */
/* Begin a show. Calling it again forgets everything but open presets. */
API void start(uint32_t seed) {
    forget(&S.memory);
    memset(&S, 0, sizeof S);
    S.seed = seed ? seed : 1;
    for (int i = 0; i < 3; i++) S.level[i] = S.level_smooth[i] = 1;
    for (int j = 0; j <= ROWS; j++) for (int i = 0; i < ROW; i++) {
        float x = i * 2.0f / COLUMNS - 1, y = (j * 2.0f / ROWS - 1) * ASPECT;
        S.gx[i] = x;
        S.rad[j][i] = sqrtf(x * x + y * y);
        S.ang[j][i] = x || y ? atan2f(y, x) : 0;
    }
    S.ready = 1;
}

/* Compute one frame. ``grid`` receives x, y, u, v for every point of the grid. */
API int frame(Preset *p, double time, double fps, double progress, float *grid, Quad *quads, int room, Draw *draws, int most,
              float area_limit, Look *look) {
    Paper out = {quads, 0, room, draws, 0, most, 0, area_limit};
    if (!S.ready || !p) return 0;
    S.time = time; S.fps = fps; S.work = 0;
    run_frame(p, progress);
    bend(p, progress);
    const double *r = p->unit->r;
    for (int n = 0; n < POINTS; n++) {
        grid[4 * n] = n % (COLUMNS + 1) * WIDTH / COLUMNS; grid[4 * n + 1] = HEIGHT - n / (COLUMNS + 1) * HEIGHT / ROWS;
        grid[4 * n + 2] = p->u[n]; grid[4 * n + 3] = p->v[n];
    }
    smooth_wave(p);
    draw_motion(&out, p, r);
    draw_units(&out, p, SHAPE, progress);
    draw_units(&out, p, WAVE, progress);
    draw_wave(&out, p);
    draw_frame(&out, r);
    unite(&out);

    memset(look, 0, sizeof *look);
    look->decay = within(r[V_decay], 0, 1.5f);
    look->gamma = (float)r[V_gamma];
    look->echo_zoom = (float)r[V_echo_zoom];
    look->echo_alpha = within(r[V_echo_alpha], 0, 1);
    int orient = (int)(((whole(r[V_echo_orient]) % 4) + 4) % 4);
    look->echo_flip_x = (float)(orient % 2); look->echo_flip_y = (float)(orient / 2);
    look->wrap = r[V_wrap] > 0.5;
    look->brighten = r[V_brighten] != 0; look->darken = r[V_darken] != 0;
    look->solarize = r[V_solarize] != 0; look->invert = r[V_invert] != 0;
    look->shade = (float)p->unit->base[V_shade];
    look->bass = (float)S.level[0]; look->mid = (float)S.level[1]; look->treb = (float)S.level[2];
    look->volume = (float)((S.level[0] + S.level[1] + S.level[2]) / 3);
    look->area = out.area;
    look->quads = out.used; look->draws = out.count; look->work = S.work;
    for (int i = 0; i < 3; i++) look->smooth[i] = (float)S.level_smooth[i];
    for (int i = V_blur1_min; i <= V_blur1_edge_darken; i++) look->blur[i - V_blur1_min] = (float)r[i];
    for (int i = 0; i < QS; i++) look->q[i] = (float)r[V_q1 + i];
    p->frame++;
    return 1;
}

/* What Python has to know: names of the numbers and of the operations, and the size of the grid. */
#define ENTRY(name) #name " "
API const char *names(void) { return NAMES(ENTRY); }
#undef ENTRY
#define ENTRY(name) "." #name " "
API const char *hidden_names(void) { return HIDDEN(ENTRY); }
#undef ENTRY
#define ENTRY(name) #name " "
API const char *operations(void) { return OPERATIONS(ENTRY); }
#undef ENTRY
API int columns(void) { return COLUMNS; }
API int rows(void) { return ROWS; }
API double number(const Preset *p, int unit, int index) {
    return unit < p->units && index < p->unit[unit].registers ? p->unit[unit].r[index] : NAN;
}
