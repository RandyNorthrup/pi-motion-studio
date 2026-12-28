/* The sound mixer: takes everything that is connected, and makes two sounds of it: one that moves the picture,
 * and one for the speakers. soundmix.py builds this file and calls it.
 *
 * Every input and every speaker has a clock of its own, and no two of them run equally fast. So each one has a
 * stock (see Stock), which is read a little faster or slower than it is filled, by less than anybody can hear.
 * That is why any number of them can play together for hours.
 *
 * On Linux a thread does the work, 200 times a second. It never waits for the picture, and the picture never
 * waits for it for longer than one such step takes. Elsewhere, for the tests, mix_step is called instead.
 */
#ifndef _WIN32
#define _GNU_SOURCE
#endif
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#define API __declspec(dllexport)
#define lock(desk) ((void)(desk))
#define unlock(desk) ((void)(desk))
#else
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <time.h>
#include <unistd.h>
#define API __attribute__((visibility("default")))
#define lock(desk) pthread_mutex_lock(&(desk)->mutex)
#define unlock(desk) pthread_mutex_unlock(&(desk)->mutex)
#endif

#define RATE 44100
#define CHANNELS 12
#define OUTPUTS 6
#define PIECE 220                       /* frames that are mixed at once: 5 ms */
#define ROOM 65536                      /* frames that a stock can hold: 1.5 s. A power of two */
#define FAR 11025                       /* frames of too much, from when on it is not worth to be gentle: a quarter of a second */
#define LONG 3528                       /* the same for what is usual: 80 ms */
#define MOST_STOCK 17640                /* what a stock may grow to by itself: 0.4 s */
#define MOST_LATE RATE                  /* the most that somebody can want on top of that: 1 s */
#define SHIFT 0.004                     /* the most that a stock is read faster or slower */
#define PULL 0.15                       /* of what is too much in a stock goes away in a second */
#define CALM 1.5                        /* seconds over which the size of a stock is looked at */
#define AGAIN 13230                     /* frames of silence up to which a gap was a disturbance, and not a pause: 0.3 s */
#define BANDS 4
#define LOOK_AHEAD 64                   /* frames that the limiter sees before they come */
#define CEILING 0.891f                  /* -1 dB. Nothing that goes to a speaker is louder */
#define DUCKED 0.25f                    /* the others while somebody speaks: -12 dB */
#define PI2 6.283185307179586
#define ENOUGH(frames) ((frames) + 4)   /* in stock to read so many of them, also a little faster */
#define MOST_COUNTED (1 << 30)          /* frames: 6.7 hours. A few hours later the number would be too large for its place */

/* What somebody has set. mix_settle brings all of it at once, between two steps, so a step never sees half of a change. */
typedef struct {
    float gain, level, pan;             /* times, times, -1 left to 1 right */
    float low_cut, bass, middle, middle_at, treble;     /* Hz or 0, dB, dB, Hz, dB */
    float even, gate;                   /* 0 to 1, and from how loud on it is let through */
    int32_t solo, picture, speaker, side, voice;        /* side: 0 both, 1 mixed, 2 the left one, 3 the right one, 4 exchanged */
                                        /* picture: 0 it does not move the show, 1 as it comes in, 2 as loud as it is in the mix */
} Strip;

typedef struct {
    float level;
    int32_t mute, side, late;           /* side as above. late: frames */
} Way;

/* What has been measured. */
typedef struct {
    float peak[2], loud, held;          /* before the fader, and by how much the compressor holds it back */
    int32_t clips, heard, stock, gaps;  /* times too loud, frames that have come, up to MOST_COUNTED, frames in stock, gaps so far */
    float quiet;                        /* seconds since there was something to hear */
    int32_t over;                       /* whether the program at the other end has ended, and the last of its sound is played */
    float deaf, lively;                 /* seconds since anything has come at all, and how much of the last seconds had something to hear, 0 to 1 */
    int32_t wanted, late;               /* frames that should be in stock, and the longest that the mixer itself has been late, in microseconds */
} Meter;

typedef struct {
    int16_t ring[ROOM * 2];
    int64_t written;                    /* frames since the beginning */
    double at;                          /* the next one to be read */
    double usual;
    int32_t target, flowing, gap, extra, begun, grown, move, last;       /* move: by how much later it has to be heard from the next piece on. last: nothing more will come */
    float fade;
} Stock;

typedef struct { float b0, b1, b2, a1, a2; } Shape;
typedef struct { float x1, x2, y1, y2; } Past;

typedef struct {
    Strip set, made;                    /* wanted, and what the shapes have been made for */
    Meter meter;
    Stock stock;
    Shape shape[BANDS];
    Past past[BANDS][2];
    int32_t used, file, bands[BANDS];
    uint8_t part[4];
    int32_t parts;
    float now[2], as_it_is, in_the_mix, to_speaker, open, envelope;     /* how loud it is at this moment. They follow slowly, or it would click */
} Channel;

typedef struct {
    Way set;
    Meter meter;
    Stock stock;
    int32_t used, file, waiting;
    int16_t left[PIECE * 2];            /* what the player has not taken yet */
    float now;
} Output;

typedef struct {
    float ring[2][ROOM][2];             /* the picture: what the audience hears by another way, and what comes out of our speakers */
    int64_t made;                       /* frames so far */
    double when;                        /* and at what time that was */
    Channel channel[CHANNELS];
    Output output[OUTPUTS];
    float master, mastered, limit, squeezed, duck;     /* wanted, now, the gain of the limiter now, the lowest of late, the others now */
    float ahead[LOOK_AHEAD][2];
    int32_t ahead_at;
    float peak[2], loud;
    int16_t *sample;                    /* a short sound to be played once */
    int32_t sample_length, sample_at, sample_to, sample_every;  /* -1: to all outputs. Frames from one to the next, or 0 for only once */
#ifndef _WIN32
    pthread_mutex_t mutex;
    pthread_t thread;
    int32_t running;
#endif
} Desk;

static float clip(float x, float low, float high) { return x < low ? low : x > high ? high : x; }

/* ---------- stock ---------- */
static void stock_start(Stock *s, int target) {
    memset(s, 0, sizeof *s);
    s->written = ROOM;                  /* as if silence had been there before, for somebody who wants it later at once */
    s->at = ROOM;
    s->target = target < 2 * PIECE ? 2 * PIECE : target > MOST_STOCK ? MOST_STOCK : target;
}

static int stock_size(const Stock *s) { return (int)((double)s->written - s->at); }

static void stock_put(Stock *s, const int16_t *sound, int frames) {
    if (frames > ROOM / 2) { sound += (frames - ROOM / 2) * 2; frames = ROOM / 2; }
    for (int done = 0; done < frames;) {
        int at = (int)(s->written & (ROOM - 1)), much = frames - done < ROOM - at ? frames - done : ROOM - at;
        memcpy(s->ring + at * 2, sound + done * 2, (size_t)much * 4);
        s->written += much;
        done += much;
    }
    if (stock_size(s) > ROOM - 8) s->at = (double)(s->written - ROOM + 8);
}

/* The next frames go over from here to another place in the stock, so that nobody hears a jump. */
static void stock_jump(Stock *s, int64_t new, float (*out)[2], int frames) {
    int64_t old = (int64_t)s->at;
    for (int i = 0; i < frames; i++) {
        const int16_t *from = s->ring + ((old + i) & (ROOM - 1)) * 2, *to = s->ring + ((new + i) & (ROOM - 1)) * 2;
        float part = (float)i / (float)frames;
        for (int side = 0; side < 2; side++) out[i][side] = (from[side] * (1 - part) + to[side] * part) * s->fade * (1 / 32768.0f);
    }
    s->at = (double)(new + frames);
}

/* From now on it is heard so many frames later than usual. While it plays, the last of it comes once more, or some of it is left out: silence as long as the delay would be worse. */
static void stock_later(Stock *s, int extra) {
    if (s->flowing) s->move += extra - s->extra;
    else if (stock_size(s) > s->target + extra) s->at = (double)(s->written - s->target - extra);
    s->extra = extra;
}

/* The next frames, as numbers from -1 to 1. Returns whether there are any. */
static int stock_take(Stock *s, float (*out)[2], int frames) {
    int wanted = s->target + s->extra, there = stock_size(s);
    if (!s->flowing) {
        s->gap += s->gap < 1 << 30 ? frames : 0;
        if (s->begun && !s->grown && there) {       /* it goes on. After a short gap it was only late, so it needs more in stock */
            if (s->gap < AGAIN && s->target < MOST_STOCK) { s->target += PIECE; wanted += PIECE; }
            s->grown = 1;
        }
        if (there < wanted && !(s->last && there)) { memset(out, 0, (size_t)frames * sizeof *out); return 0; }
        s->flowing = s->begun = 1;
        s->fade = 0;
        s->usual = there;
    }
    if (there < ENOUGH(frames)) {       /* the music is over, or it is late */
        int rest = there > 3 ? there - 3 : 0;
        for (int i = 0; i < frames; i++) {
            const int16_t *from = s->ring + (((int64_t)s->at + i) & (ROOM - 1)) * 2;
            float fade = i < rest ? 1.0f - (float)i / (float)rest : 0.0f;
            out[i][0] = from[0] * fade * (s->fade / 32768.0f);
            out[i][1] = from[1] * fade * (s->fade / 32768.0f);
        }
        s->at = (double)s->written;
        s->flowing = s->gap = s->grown = s->move = 0;
        return rest > 0;
    }
    if (s->move) {
        int64_t old = (int64_t)s->at, new = old - s->move;
        if (new > s->written - frames) new = s->written - frames;
        s->usual -= (double)(new - old);
        s->move = 0;
        stock_jump(s, new, out, frames);
        return 1;
    }
    double seconds = (double)frames / RATE;
    s->usual += (there - s->usual) * (seconds / CALM);
    double step = (s->usual - wanted) * PULL / RATE;
    step = 1.0 + (step > SHIFT ? SHIFT : step < -SHIFT ? -SHIFT : step);
    if (step < 1.00001 && step > 0.99999) step = 1.0;
    if (there > wanted + FAR || s->usual > wanted + LONG) {     /* after a disturbance everything came at once: from what is due over to what is new */
        stock_jump(s, s->written - wanted, out, frames);
        s->usual = wanted;
        return 1;
    }
    double at = s->at;
    if (step == 1.0 && at == floor(at)) {
        for (int i = 0; i < frames; i++) {
            const int16_t *from = s->ring + (((int64_t)at + i) & (ROOM - 1)) * 2;
            out[i][0] = from[0] * (1 / 32768.0f);
            out[i][1] = from[1] * (1 / 32768.0f);
        }
        at += frames;
    } else {
        int64_t whole = (int64_t)at;    /* never below 1, see stock_start */
        float part = (float)(at - (double)whole), by = (float)(step - 1.0);
        for (int i = 0; i < frames; i++) {
            const int16_t *a = s->ring + ((whole - 1) & (ROOM - 1)) * 2, *b = s->ring + (whole & (ROOM - 1)) * 2;
            const int16_t *c = s->ring + ((whole + 1) & (ROOM - 1)) * 2, *d = s->ring + ((whole + 2) & (ROOM - 1)) * 2;
            for (int side = 0; side < 2; side++) {      /* a curve through four of them */
                float y0 = a[side], y1 = b[side], y2 = c[side], y3 = d[side];
                float k1 = 0.5f * (y2 - y0), k2 = y0 - 2.5f * y1 + 2.0f * y2 - 0.5f * y3, k3 = 0.5f * (y3 - y0) + 1.5f * (y1 - y2);
                out[i][side] = (((k3 * part + k2) * part + k1) * part + y1) * (1 / 32768.0f);
            }
            part += by;
            whole++;
            if (part >= 1.0f) { part -= 1.0f; whole++; }
            else if (part < 0.0f) { part += 1.0f; whole--; }
        }
        at = (double)whole + part;
    }
    s->at = at;
    if (s->fade < 1.0f) {               /* begin softly */
        for (int i = 0; i < frames; i++) {
            float fade = s->fade + (1.0f - s->fade) * (float)i / (float)frames;
            out[i][0] *= fade;
            out[i][1] *= fade;
        }
        s->fade = 1.0f;
    }
    return 1;
}

/* ---------- tone ---------- */
static Shape shaped(int kind, float hz, float db) {
    double w = PI2 * hz / RATE, c = cos(w), s = sin(w), a = pow(10, db / 40), b0, b1, b2, a0, a1, a2;
    if (kind == 0) {                    /* low cut */
        double alpha = s / (2 * 0.7071);
        b0 = b2 = (1 + c) / 2; b1 = -(1 + c); a0 = 1 + alpha; a1 = -2 * c; a2 = 1 - alpha;
    } else if (kind == 2) {             /* the middle */
        double alpha = s / (2 * 0.9);
        b0 = 1 + alpha * a; b1 = a1 = -2 * c; b2 = 1 - alpha * a; a0 = 1 + alpha / a; a2 = 1 - alpha / a;
    } else {                            /* below or above */
        double alpha = s / 2 * sqrt(2.0), root = 2 * sqrt(a) * alpha, way = kind == 1 ? 1 : -1;
        b0 = a * ((a + 1) - way * (a - 1) * c + root); b1 = way * 2 * a * ((a - 1) - way * (a + 1) * c); b2 = a * ((a + 1) - way * (a - 1) * c - root);
        a0 = (a + 1) + way * (a - 1) * c + root; a1 = -way * 2 * ((a - 1) + way * (a + 1) * c); a2 = (a + 1) + way * (a - 1) * c - root;
    }
    return (Shape){(float)(b0 / a0), (float)(b1 / a0), (float)(b2 / a0), (float)(a1 / a0), (float)(a2 / a0)};
}

static void tone(Channel *c, float (*sound)[2]) {
    const Strip *set = &c->set;
    Strip *made = &c->made;
    const float hz[BANDS] = {set->low_cut, 120, set->middle_at, 5000}, db[BANDS] = {0, set->bass, set->middle, set->treble};
    const float hz_made[BANDS] = {made->low_cut, 120, made->middle_at, 5000}, db_made[BANDS] = {0, made->bass, made->middle, made->treble};
    for (int band = 0; band < BANDS; band++) {
        int on = band == 0 ? hz[0] > 1 : db[band] > 0.05f || db[band] < -0.05f;
        if (on && (!c->bands[band] || hz[band] != hz_made[band] || db[band] != db_made[band]))
            c->shape[band] = shaped(band, clip(hz[band], 10, 16000), clip(db[band], -24, 24));
        if (on && !c->bands[band]) memset(c->past[band], 0, sizeof c->past[band]);
        c->bands[band] = on;
        if (!on) continue;
        Shape k = c->shape[band];
        for (int side = 0; side < 2; side++) {
            Past p = c->past[band][side];
            for (int i = 0; i < PIECE; i++) {
                float x = sound[i][side], y = k.b0 * x + k.b1 * p.x1 + k.b2 * p.x2 - k.a1 * p.y1 - k.a2 * p.y2;
                p.x2 = p.x1; p.x1 = x; p.y2 = p.y1; p.y1 = y;
                sound[i][side] = y;
            }
            if (fabsf(p.y1) < 1e-15f) p.y1 = p.y2 = 0;      /* numbers near nothing make some processors slow */
            c->past[band][side] = p;
        }
    }
    *made = *set;
}

static void chosen_sides(float (*sound)[2], int side) {
    if (side < 1) return;
    for (int i = 0; i < PIECE; i++) {
        float left = sound[i][0], right = sound[i][1];
        if (side == 1) left = right = 0.5f * (left + right);
        else if (side == 2) right = left;
        else if (side == 3) left = right;
        else { float keep = left; left = right; right = keep; }
        sound[i][0] = left;
        sound[i][1] = right;
    }
}

/* How loud it is. The needle falls by 20 dB in a second. */
static void measure(Meter *m, float (*sound)[2]) {
    float top[2] = {0, 0}, sum = 0;
    for (int i = 0; i < PIECE; i++) for (int side = 0; side < 2; side++) {
        float x = fabsf(sound[i][side]);
        if (x > top[side]) top[side] = x;
        sum += x * x;
    }
    for (int side = 0; side < 2; side++) m->peak[side] = top[side] > m->peak[side] * 0.9886f ? top[side] : m->peak[side] * 0.9886f;
    m->clips += top[0] >= 0.999f || top[1] >= 0.999f;
    m->loud += (sqrtf(sum / (2 * PIECE)) - m->loud) * 0.1f;
    m->quiet = m->loud > 0.004f ? 0 : m->quiet + (float)PIECE / RATE;
    m->lively += ((m->loud > 0.004f) - m->lively) * 0.005f;
}

/* The gate and what evens a voice out. Both look at 20 frames at once. */
static void hold(Channel *c, float (*sound)[2]) {
    float even = clip(c->set.even, 0, 1), gate = c->set.gate, from = 0.5f - 0.44f * even, makeup = 1 + 2.0f * even;
    c->meter.held = 1;
    if (even <= 0.001f && gate <= 0.0001f) { c->open = 1; return; }
    for (int at = 0; at < PIECE; at += 20) {
        float top = 0, gain = 1;
        for (int i = at; i < at + 20; i++) {
            float x = fabsf(sound[i][0]), y = fabsf(sound[i][1]);
            top = x > top ? x : top;
            top = y > top ? y : top;
        }
        c->envelope += (top - c->envelope) * (top > c->envelope ? 0.09f : 0.0035f);     /* 5 ms and 130 ms */
        if (even > 0.001f) {
            if (c->envelope > from) { gain = powf(c->envelope / from, -0.7f); if (gain < c->meter.held) c->meter.held = gain; }     /* about 3 to 1 */
            gain *= makeup;
        }
        float before = c->open;
        c->open += gate > 0.0001f && c->envelope < gate ? (0 - c->open) * 0.004f : (1 - c->open) * 0.2f;
        for (int i = 0; i < 20; i++) {
            float much = gain * (before + (c->open - before) * (float)i / 20);
            sound[at + i][0] *= much;
            sound[at + i][1] *= much;
        }
    }
}

/* ---------- the desk ---------- */
API Desk *mix_new(void) {
    Desk *desk = calloc(1, sizeof *desk);
    if (!desk) return 0;
    desk->master = desk->mastered = desk->limit = desk->squeezed = desk->duck = 1;
    for (int i = 0; i < CHANNELS; i++) desk->channel[i].file = -1;
    for (int i = 0; i < OUTPUTS; i++) desk->output[i].file = -1;
#ifndef _WIN32
    pthread_mutexattr_t kind;
    pthread_mutexattr_init(&kind);
    pthread_mutexattr_setprotocol(&kind, PTHREAD_PRIO_INHERIT);
    pthread_mutex_init(&desk->mutex, &kind);
#endif
    return desk;
}

/* How everything is set: one for each channel, one for each output, and the level of all of them together. */
API void mix_settle(Desk *desk, const Strip *strips, const Way *ways, float master) {
    lock(desk);
    for (int n = 0; n < CHANNELS; n++) desk->channel[n].set = strips[n];
    for (int n = 0; n < OUTPUTS; n++) desk->output[n].set = ways[n];
    desk->master = master;
    unlock(desk);
}

/* What has been measured, all of it at the same moment. sum: left, right, how much the limiter had to do lately, and how much the others are held back while somebody speaks. */
API void mix_meters(Desk *desk, Meter *channels, Meter *outputs, float *sum) {
    lock(desk);
    for (int n = 0; n < CHANNELS; n++) channels[n] = desk->channel[n].meter;
    for (int n = 0; n < OUTPUTS; n++) outputs[n] = desk->output[n].meter;
    sum[0] = desk->peak[0];
    sum[1] = desk->peak[1];
    sum[2] = desk->squeezed;
    sum[3] = desk->duck;
    unlock(desk);
}

/* ``file``: where its sound comes from, or -1 if somebody brings it with mix_feed. ``stock``: how many frames it needs in stock. */
API void mix_open(Desk *desk, int number, int file, int stock) {
    Channel *c = &desk->channel[number];
    lock(desk);
    memset(&c->meter, 0, sizeof c->meter);
    memset(c->past, 0, sizeof c->past);
    stock_start(&c->stock, stock);
    c->parts = 0;
    c->now[0] = c->now[1] = c->as_it_is = c->in_the_mix = c->to_speaker = c->open = c->envelope = 0;
    c->file = file;
    c->used = 1;
    unlock(desk);
}

API void mix_close(Desk *desk, int number) {
    lock(desk);
    desk->channel[number].used = 0;
    desk->channel[number].file = -1;
    memset(&desk->channel[number].meter, 0, sizeof(Meter));
    unlock(desk);
}

API void mix_play_to(Desk *desk, int number, int file, int stock) {
    Output *o = &desk->output[number];
    lock(desk);
    memset(&o->meter, 0, sizeof o->meter);
    stock_start(&o->stock, stock);
    o->waiting = 0;
    o->now = o->set.mute ? 0 : o->set.level;
    o->file = file;
    o->used = 1;
    unlock(desk);
}

API void mix_leave(Desk *desk, int number) {
    lock(desk);
    desk->output[number].used = 0;
    desk->output[number].file = -1;
    memset(&desk->output[number].meter, 0, sizeof(Meter));
    unlock(desk);
}

static void feed(Channel *c, const uint8_t *data, int bytes) {
    while (c->parts && bytes) {         /* a program may give half a frame */
        c->part[c->parts++] = *data++;
        bytes--;
        if (c->parts == 4) {
            int16_t frame[2];
            memcpy(frame, c->part, 4);
            stock_put(&c->stock, frame, 1);
            c->parts = 0;
        }
    }
    int frames = bytes / 4;
    if (frames) {
        int16_t whole[PIECE * 2];
        for (int done = 0; done < frames; done += PIECE) {      /* copied, because the place in memory may be odd */
            int much = frames - done < PIECE ? frames - done : PIECE;
            memcpy(whole, data + done * 4, (size_t)much * 4);
            stock_put(&c->stock, whole, much);
        }
        if (c->meter.heard < MOST_COUNTED) c->meter.heard += frames;
        c->meter.deaf = 0;
    }
    for (int i = frames * 4; i < bytes; i++) c->part[c->parts++] = data[i];
}

API void mix_feed(Desk *desk, int number, const uint8_t *data, int bytes) {
    lock(desk);
    if (desk->channel[number].used) feed(&desk->channel[number], data, bytes);
    unlock(desk);
}

/* Play a short sound. ``to``: which output, or -1 for the sound of all of them. ``every``: how many frames later it comes again, or 0. Without any frames it ends. */
API void mix_sample(Desk *desk, const int16_t *sound, int frames, int to, int every) {
    int16_t *own = malloc((size_t)frames * 4 + 4), *old;
    if (!own) return;
    memcpy(own, sound, (size_t)frames * 4);
    lock(desk);
    old = desk->sample;
    if (frames < 1) { free(own); own = 0; }
    desk->sample = own;
    desk->sample_every = every;
    desk->sample_length = frames;
    desk->sample_at = 0;
    desk->sample_to = to;
    unlock(desk);
    free(old);
}

static void step(Desk *desk) {
    float sound[PIECE][2], picture[2][PIECE][2], speaker[PIECE][2], extra[PIECE][2];
    int alone = 0, sample = 0;
    float voice = 0;
    memset(picture, 0, sizeof picture);
    memset(speaker, 0, sizeof speaker);
    for (int n = 0; n < CHANNELS; n++) {
        Channel *c = &desk->channel[n];
        int plays = c->used && c->set.speaker;
        alone |= plays && c->set.solo;
        if (plays && c->set.voice && c->meter.loud * c->set.level > 0.012f) voice = 1;
    }
    desk->duck += voice ? (DUCKED - desk->duck) * 0.08f : (1 - desk->duck) * 0.008f;    /* 60 ms and 600 ms */
    for (int n = 0; n < CHANNELS; n++) {
        Channel *c = &desk->channel[n];
        if (!c->used) continue;
        c->meter.deaf += (float)PIECE / RATE;
        c->meter.stock = stock_size(&c->stock);
        c->meter.wanted = c->stock.target;
        int before = c->stock.flowing, there = stock_take(&c->stock, sound, PIECE);
        c->meter.gaps += before && !c->stock.flowing;
        c->meter.over = c->stock.last && !c->stock.flowing;
        if (there) {
            chosen_sides(sound, c->set.side);
            if (c->set.gain != 1) for (int i = 0; i < PIECE; i++) { sound[i][0] *= c->set.gain; sound[i][1] *= c->set.gain; }
            tone(c, sound);
            hold(c, sound);
        }
        measure(&c->meter, sound);
        float on = alone && !c->set.solo && (c->set.speaker || c->set.picture != 2) ? 0 : c->set.level, pan = clip(c->set.pan, -1, 1);
        float to[2] = {on * (pan > 0 ? 1 - pan : 1), on * (pan < 0 ? 1 + pan : 1)};
        float shown = c->set.picture == 1, mixed = c->set.picture == 2, played = c->set.speaker ? (c->set.voice ? 1 : desk->duck) : 0;
        if (!there && !before) { c->now[0] = to[0]; c->now[1] = to[1]; c->as_it_is = shown; c->in_the_mix = mixed; c->to_speaker = played; continue; }
        float (*bus)[2] = picture[c->set.speaker != 0];
        for (int side = 0; side < 2; side++) {
            float now = c->now[side], by = (to[side] - now) * 0.25f / PIECE;      /* about 20 ms until it is there */
            float seen = c->as_it_is, seen_by = (shown - seen) * 0.25f / PIECE, in = c->in_the_mix, in_by = (mixed - in) * 0.25f / PIECE, out = c->to_speaker, out_by = (played - out) * 0.25f / PIECE;
            for (int i = 0; i < PIECE; i++) {
                float x = sound[i][side] * (now + by * (float)i);
                bus[i][side] += sound[i][side] * (seen + seen_by * (float)i) + x * (in + in_by * (float)i);
                speaker[i][side] += x * (out + out_by * (float)i);
            }
            c->now[side] = now + by * PIECE;
        }
        c->as_it_is += (shown - c->as_it_is) * 0.25f;
        c->in_the_mix += (mixed - c->in_the_mix) * 0.25f;
        c->to_speaker += (played - c->to_speaker) * 0.25f;
    }
    if (desk->sample) {
        memset(extra, 0, sizeof extra);
        for (int i = 0; i < PIECE; i++, desk->sample_at++) {
            if (desk->sample_every && desk->sample_at >= desk->sample_every) desk->sample_at = 0;
            if (desk->sample_at < desk->sample_length) for (int side = 0; side < 2; side++) extra[i][side] = desk->sample[desk->sample_at * 2 + side] * (1 / 32768.0f);
        }
        sample = 1;
        if (desk->sample_to < 0) for (int i = 0; i < PIECE; i++) for (int side = 0; side < 2; side++) {
            picture[1][i][side] += extra[i][side];
            speaker[i][side] += extra[i][side];
        }
        if (!desk->sample_every && desk->sample_at >= desk->sample_length) { free(desk->sample); desk->sample = 0; }
    }
    for (int bus = 0; bus < 2; bus++) {
        int at = (int)(desk->made & (ROOM - 1)), first = ROOM - at < PIECE ? ROOM - at : PIECE;
        memcpy(desk->ring[bus] + at, picture[bus], (size_t)first * sizeof *speaker);
        memcpy(desk->ring[bus], picture[bus] + first, (size_t)(PIECE - first) * sizeof *speaker);
    }
    desk->made += PIECE;

    /* The sum, and never too loud: the limiter knows what comes 1.5 ms before it is there. */
    float master = desk->mastered, by = (desk->master - master) * 0.25f / PIECE;
    desk->squeezed += (1 - desk->squeezed) * 0.01f;
    for (int i = 0; i < PIECE; i++) {
        float left = speaker[i][0] * master, right = speaker[i][1] * master, top = fabsf(left) > fabsf(right) ? fabsf(left) : fabsf(right);
        master += by;
        float *old = desk->ahead[desk->ahead_at], need = top > CEILING ? CEILING / top : 1;
        speaker[i][0] = old[0];
        speaker[i][1] = old[1];
        old[0] = left;
        old[1] = right;
        desk->ahead_at = (desk->ahead_at + 1) % LOOK_AHEAD;
        desk->limit += need < desk->limit ? (need - desk->limit) * 0.12f : (1 - desk->limit) * 0.0003f;
        for (int side = 0; side < 2; side++) speaker[i][side] = clip(speaker[i][side] * desk->limit, -CEILING, CEILING);
    }
    if (desk->limit < desk->squeezed) desk->squeezed = desk->limit;
    desk->mastered = master;
    for (int side = 0; side < 2; side++) {
        float top = 0;
        for (int i = 0; i < PIECE; i++) top = fabsf(speaker[i][side]) > top ? fabsf(speaker[i][side]) : top;
        desk->peak[side] = top > desk->peak[side] * 0.9886f ? top : desk->peak[side] * 0.9886f;
    }
    for (int n = 0; n < OUTPUTS; n++) {
        Output *o = &desk->output[n];
        if (!o->used) continue;
        int16_t whole[PIECE * 2];
        memcpy(sound, speaker, sizeof sound);
        if (sample && desk->sample_to == n) for (int i = 0; i < PIECE; i++) { sound[i][0] = clip(sound[i][0] + extra[i][0], -1, 1); sound[i][1] = clip(sound[i][1] + extra[i][1], -1, 1); }
        chosen_sides(sound, o->set.side);
        float goal = o->set.mute ? 0 : o->set.level, now = o->now, change = (goal - now) * 0.25f / PIECE;
        for (int i = 0; i < PIECE; i++, now += change) for (int side = 0; side < 2; side++) sound[i][side] = clip(sound[i][side] * now, -CEILING, CEILING);
        o->now = now;
        measure(&o->meter, sound);
        for (int i = 0; i < PIECE * 2; i++) whole[i] = (int16_t)lrintf(sound[i / 2][i % 2] * 32767.0f);
        int late = o->set.late < 0 ? 0 : o->set.late > MOST_LATE ? MOST_LATE : o->set.late;
        if (late != o->stock.extra) stock_later(&o->stock, late);
        stock_put(&o->stock, whole, PIECE);
    }
}

/* What an output plays next, for the tests and for the thread. */
static void take_out(Output *o, int16_t *whole) {
    float sound[PIECE][2];
    int before = o->stock.flowing;
    stock_take(&o->stock, sound, PIECE);
    o->meter.gaps += before && !o->stock.flowing;
    if (o->meter.heard < MOST_COUNTED) o->meter.heard += PIECE;
    o->meter.stock = (int32_t)o->stock.usual;
    o->meter.wanted = o->stock.target + o->stock.extra;
    for (int i = 0; i < PIECE * 2; i++) whole[i] = (int16_t)lrintf(clip(sound[i / 2][i % 2], -1, 1) * 32767.0f);
}

/* For the tests: mix so many pieces at this time. */
API void mix_step(Desk *desk, int pieces, double now) {
    lock(desk);
    for (int i = 0; i < pieces; i++) step(desk);
    desk->when = now;
    unlock(desk);
}

API void mix_take(Desk *desk, int number, int16_t *sound, int pieces) {
    lock(desk);
    for (int i = 0; i < pieces; i++) take_out(&desk->output[number], sound + i * PIECE * 2);
    unlock(desk);
}

/* The sound for the picture at this time: ``frames`` of them up to now. What comes out of our own speakers may have to be older than the rest: seconds. */
API void mix_picture(Desk *desk, int16_t *out, int frames, double now, double ago, double ago_ours) {
    lock(desk);
    double since = desk->when > 0 ? (now - desk->when) * RATE : 0;
    if (since < 0) since = 0;
    if (since > PIECE * 4) since = PIECE * 4;
    int64_t start[2];
    for (int bus = 0; bus < 2; bus++) {
        double back = (bus ? ago_ours : ago) * RATE - since;
        int64_t late = back > 0 ? (int64_t)(back + 0.5) : 0;
        if (late > ROOM - frames - PIECE) late = ROOM - frames - PIECE;
        start[bus] = desk->made - late - frames;
    }
    for (int i = 0; i < frames; i++) for (int side = 0; side < 2; side++) {
        float x = 0;
        for (int bus = 0; bus < 2; bus++) if (start[bus] + i >= 0) x += desk->ring[bus][(start[bus] + i) & (ROOM - 1)][side];
        out[i * 2 + side] = (int16_t)lrintf(clip(x, -1, 1) * 32767.0f);
    }
    unlock(desk);
}

/* ---------- the thread ---------- */
#ifndef _WIN32
static double seconds(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

static void hear(Channel *c) {
    uint8_t data[1 << 14];
    for (int most = 0; most < 8; most++) {
        ssize_t much = read(c->file, data, sizeof data);
        if (much > 0) { feed(c, data, (int)much); if (much < (ssize_t)sizeof data) return; }
        else if (much == 0 || (errno != EAGAIN && errno != EINTR)) { c->stock.last = 1; c->file = -1; return; }     /* the program has ended */
        else return;
    }
}

/* The pace comes from the player: it takes as much as can be heard. One that has been late takes a lot at once. What is
 * not there yet comes with the next steps then, because the player has some in stock itself. Silence would be heard. */
static void speak(Output *o) {
    for (int most = 0; most < 64; most++) {
        if (!o->waiting) {
            if (o->stock.flowing && stock_size(&o->stock) < ENOUGH(PIECE)) return;
            take_out(o, o->left);
            o->waiting = sizeof o->left;
        }
        ssize_t much = write(o->file, (uint8_t *)o->left + sizeof o->left - (size_t)o->waiting, (size_t)o->waiting);
        if (much > 0) { o->waiting -= (int)much; if (o->waiting) return; }
        else if (much < 0 && (errno == EAGAIN || errno == EINTR)) return;
        else { o->meter.over = 1; o->file = -1; return; }
    }
}

static void *work(void *given) {
    Desk *desk = given;
    double next = seconds();
    struct sched_param first = {.sched_priority = 10};
    pthread_setschedparam(pthread_self(), SCHED_RR, &first);    /* before everything else, if that is allowed */
#ifdef __linux__
    pthread_setname_np(pthread_self(), "mixer");
#endif
    while (__atomic_load_n(&desk->running, __ATOMIC_ACQUIRE)) {
        double now = seconds();
        if (now < next) {
            double rest = next - now;
            struct timespec t = {0, (long)(rest * 1e9)};
            nanosleep(&t, 0);
            continue;
        }
        if (now - next > 0.25) next = now;      /* the computer was asleep */
        lock(desk);
        int late = (int)((now - next) * 1e6);
        for (int n = 0; n < OUTPUTS; n++) if (late > desk->output[n].meter.late) desk->output[n].meter.late = late;
        for (int n = 0; n < CHANNELS; n++) if (desk->channel[n].used && desk->channel[n].file >= 0) hear(&desk->channel[n]);
        while (next <= now) { step(desk); next += (double)PIECE / RATE; }
        desk->when = next - (double)PIECE / RATE;
        for (int n = 0; n < OUTPUTS; n++) if (desk->output[n].used && desk->output[n].file >= 0) speak(&desk->output[n]);
        unlock(desk);
    }
    return 0;
}

API int mix_start(Desk *desk) {
    if (desk->running) return 1;
    desk->running = 1;
    if (pthread_create(&desk->thread, 0, work, desk)) desk->running = 0;
    return desk->running;
}
#else
API int mix_start(Desk *desk) { (void)desk; return 0; }
#endif

API void mix_free(Desk *desk) {
#ifndef _WIN32
    if (desk->running) {
        __atomic_store_n(&desk->running, 0, __ATOMIC_RELEASE);
        pthread_join(desk->thread, 0);
    }
    pthread_mutex_destroy(&desk->mutex);
#endif
    free(desk->sample);
    free(desk);
}
