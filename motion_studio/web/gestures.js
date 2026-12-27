"use strict";

/* What several fingers do with shapes: the arithmetic, and which finger has what in its hand.
   lightshow/gestures.py is the same for the projection and for tablets. Both have to pass the examples in tests/gestures.json.
   Places are pairs of numbers in units that are as long across as down, such as points of the projection. */

const CLOSE = 12;           // units: two fingers that are nearer than this at first tell nothing about a size or a direction
const TOGETHER = 0.5;       // seconds in which a finger beside a shape and one on it belong together

/* What brings the old places of one or two fingers to the new ones: [a, b, x, y, turn], for carried.
   Two fingers move, turn and size at once, around the point between them. slack are the degrees that they turn without meaning it,
   least and most the limits of the size, and near is the turn of the last time, so that it may go on after half a circle. */
function change(before, now, { slack = 0, least = 0, most = Infinity, near = 0 } = {}) {
  let [[ox, oy]] = before, [[nx, ny]] = now, size = 1, turn = 0;
  if (before.length > 1) {
    const [[across, down], [wide, high]] = [before, now].map(([first, second]) => [second[0] - first[0], second[1] - first[1]]), far = Math.hypot(across, down);
    [[ox, oy], [nx, ny]] = [before, now].map(([first, second]) => [(first[0] + second[0]) / 2, (first[1] + second[1]) / 2]);
    if (far >= CLOSE) {
      size = Math.hypot(wide, high) / far;
      turn = Math.atan2(across * high - down * wide, across * wide + down * high) * 180 / Math.PI;
    }
    turn += 360 * Math.round((near - turn) / 360);
  }
  size = Math.min(most, Math.max(least, size));
  const meant = Math.sign(turn) * Math.max(0, Math.abs(turn) - slack) * Math.PI / 180, a = size * Math.cos(meant), b = size * Math.sin(meant);
  return [a, b, nx - a * ox + b * oy, ny - b * ox - a * oy, turn];
}

/* Where places are after a change. */
const carried = ([a, b, x, y], places) => places.map(([across, down]) => [a * across - b * down + x, b * across + a * down + y]);

/* All fingers on one surface. A shape is taken anew whenever a finger comes or goes, so that nothing jumps.
   A grip is what one finger or two have in their hand: its kind is corner, stop, zone, ground, or spare for a finger too many.
   rounds counts from the first finger to the last: that is one step for undo. */
class Hands {
  constructor() { this.fingers = new Map(); this.grips = []; this.rounds = 0; this.taken = {}; }

  /* A finger lands on a zone, on one of its corners or on a point of its path, or on the empty ground. zones are all that lie there. */
  down(number, at, when = 0, { zone = "", zones = [], corner = null, stop = null, chosen = "" } = {}) {
    this.up(number);        // its end got lost
    if (!this.fingers.size) this.rounds += 1;
    const [kind, place] = corner !== null ? ["corner", corner] : stop !== null ? ["stop", stop] : [zone ? "zone" : "ground", -1];
    const finger = { landed: at, began: at, at, when, zones, moved: false };
    let grip = this.joins(finger, kind, zone, place, chosen);
    if (!grip) this.grips.push(grip = { kind, zone, place, fingers: [], turn: 0, alone: true });
    this.fingers.set(number, finger);
    grip.fingers.push(number);
    grip.alone = grip.fingers.length === 1;
    this.take(grip.zone);
    return grip;
  }

  /* A finger is somewhere else. It only moves something once it is further away than slack, and that much is left out so that nothing jumps.
     whole: it counts afterwards, as with a mouse, which means the place that it points at. */
  move(number, at, slack = 0, whole = false) {
    const finger = this.fingers.get(number);
    if (!finger) return;
    const { landed } = finger, far = Math.hypot(at[0] - landed[0], at[1] - landed[1]);
    finger.at = at;
    if (finger.moved || far <= slack) return;
    finger.moved = true;
    if (!whole && finger.began === landed && this.of(number).fingers.length === 1) finger.began = landed.map((start, axis) => start + (at[axis] - start) * slack / far);
  }

  /* A finger is gone. Returns what it had, and whether it only tapped that. */
  up(number) {
    const finger = this.fingers.get(number), grip = this.of(number);
    this.fingers.delete(number);
    if (!grip) return [null, false];
    grip.fingers = grip.fingers.filter((each) => each !== number);
    if (!grip.fingers.length) this.grips = this.grips.filter((each) => each !== grip);
    this.take(grip.zone);
    return [grip, grip.alone && !finger.moved];
  }

  /* Fingers that had something else have all of this zone now. */
  give(grip, zone) {
    this.whole(grip, zone);
    this.take(zone);
  }

  clear() { this.fingers.clear(); this.grips = []; }

  of(number) { return this.grips.find((grip) => grip.fingers.includes(number)) || null; }

  /* Everything that is in a hand of this zone, or of the ground. */
  on(zone) { return this.grips.filter((grip) => grip.zone === zone && grip.kind !== "spare"); }

  get zones() { return [...new Set(this.grips.map((grip) => grip.zone).filter(Boolean))]; }

  /* What its fingers have done since it was taken, or null as long as that is nothing. */
  change(grip, limits = {}) {
    const fingers = grip.fingers.map((number) => this.fingers.get(number));
    if (fingers.length < 2 && !fingers[0].moved) return null;
    const how = change(fingers.map((finger) => finger.began), fingers.map((finger) => finger.at), { near: grip.turn, ...limits });
    [,,,, grip.turn] = how;
    return how;
  }

  /* From here on it is moved from where it is now. */
  take(zone) {
    this.taken[zone] = (this.taken[zone] || 0) + 1;
    for (const grip of this.on(zone)) {
      grip.turn = 0;
      for (const number of grip.fingers) this.fingers.get(number).began = this.fingers.get(number).at;
    }
  }

  /* Now it is all of the shape that is in the hand. */
  whole(grip, zone) { return Object.assign(grip, { kind: "zone", zone, place: -1 }); }

  /* What the finger takes together with another one. null: something of its own. */
  joins(finger, kind, zone, place, chosen) {
    const spare = () => { const grip = { kind: "spare", zone: "", place: -1, fingers: [], turn: 0, alone: true }; this.grips.push(grip); return grip; };
    const single = this.grips.filter((grip) => grip.fingers.length === 1 && ["zone", "corner", "stop"].includes(grip.kind)), first = (grip) => this.fingers.get(grip.fingers[0]);
    const steady = single.filter((grip) => grip.kind === "zone" || !first(grip).moved);      // whoever pulls a corner is not disturbed
    const mine = zone ? this.on(zone) : [], whole = mine.find((grip) => grip.kind === "zone"), ground = this.on("")[0];
    if (whole) return single.includes(whole) ? whole : spare();
    if (mine.length && (kind === "zone" || mine.some((grip) => grip.kind === kind && grip.place === place))) return mine.length === 1 && steady.includes(mine[0]) ? this.whole(mine[0], zone) : spare();
    if (kind === "zone" || kind === "ground") {
      for (const grip of steady) {
        const other = first(grip);
        if (!zone || other.zones.includes(zone)) return this.whole(grip, grip.zone);        // beside the shape, or on something larger below it
        if (zone === chosen && finger.zones.includes(grip.zone) && !other.moved) return this.whole(grip, zone);
      }
    }
    if (kind === "ground") return this.zones.length || ground?.fingers.length > 1 ? spare() : ground || null;
    if (ground?.fingers.length > 1) return spare();
    if (ground && zone === chosen && !first(ground).moved && finger.when - first(ground).when < TOGETHER) return this.whole(ground, zone);
    return null;
  }
}

if (typeof module !== "undefined") module.exports = { change, carried, Hands };
