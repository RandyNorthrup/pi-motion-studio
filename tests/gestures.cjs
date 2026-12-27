/* Runs the examples of gestures.json through the code of the page. test_gestures.py calls it and compares. */
const { motion, carried, Hands } = require("../motion_studio/web/gestures.js");
const { changes, hands } = require("./gestures.json");

const name = ({ kind, zone, place, fingers }) => [kind + (place >= 0 ? place : ""), zone || "-", ...fingers].join(" ");

function play({ steps, slack = 0 }) {
  const all = new Hands();
  return steps.map(({ down, move, up, at, now = 0, places, ...on }) => {
    let tapped = null, grip = null;
    if (down) all.down(down, at, now, on);
    else if (move) all.move(move, at, slack);
    else [, tapped] = all.up(up);
    if (places) [grip] = all.grips;
    const how = grip && all.change(grip);
    return { grips: all.grips.map(name), tapped, places: grip && (how ? carried(how, places) : places) };
  });
}

process.stdout.write(JSON.stringify({
  changes: changes.map(({ before, now, limits, places }) => { const how = motion(before, now, limits); return { places: carried(how, places), turn: how[4] }; }),
  hands: hands.map(play),
}));
