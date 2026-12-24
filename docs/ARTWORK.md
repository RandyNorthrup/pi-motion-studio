# Images, maps, sound and font

| What | Where | Source and terms |
|---|---|---|
| Backdrops, postcards and sprites | `assets/bg`, `assets/sheets` | Made for this project with OpenAI's image generator from the prompts below, then cut out, scaled and packed by `scripts/build_art.py` |
| Globe by day and by night | `assets/world/globe_day.jpg`, `globe_night.jpg` | NASA Earth Observatory, [Blue Marble Next Generation](https://visibleearth.nasa.gov/collection/1484/blue-marble) and [Black Marble 2016](https://earthobservatory.nasa.gov/features/NightLights). Free to use, NASA asks to be named as the source. Prepared by `scripts/build_world.py` |
| Borders and names of countries | `countries.json`, `*_ids.png` and `map_land.png` in `assets/world` | [Natural Earth](https://www.naturalearthdata.com/), 1:50m countries, public domain. Prepared by `scripts/build_world.py` |
| Clouds, noise, lights and shadows | `assets/world/clouds.jpg`, `assets/noise.png`, `gfx.py` | Computed. Part of this project |
| Music and sound effects | `assets/audio` | Composed and synthesized by `scripts/build_audio.py`. Part of this project |
| Lettering | `assets/fonts` | [Lilita One](https://fonts.google.com/specimen/Lilita+One) by Juan Montoreano, [SIL Open Font License 1.1](../motion_studio/assets/fonts/OFL.txt). `scripts/build_letters.py` draws `letters.png` from it |

The melodies of the rainbow piano are traditional and in the public domain.

## Art direction

Every prompt except the one for the party objects contains this description, so that all scenes look like parts of one film:

> High-end 3D computer animated family feature film. Rounded appealing shapes, rich saturated but harmonious colors, soft global illumination, warm key light from the upper left, subtle subsurface glow, tactile materials, clean readable silhouettes. Original designs only. No text, no letters, no logos, no user interface, no borders.

Backdrops for floors add: *camera looks straight down, no horizon, evenly lit, calm open middle in clear mid-tones, richer detail only near the edges.* Animals add: *each row is one subject in a smooth 4 pose motion cycle at identical scale, seen from directly overhead, head pointing to the right.*


## Sprite sheets

- **animals:** Twelve adorable whole animals, three-quarter front view, sitting or standing: panda; kangaroo; lion; elephant; polar bear; llama; camel; toucan; bald eagle; tiger; red fox; blue whale.
- **arctic:** Row 1: a cute penguin sliding on its belly and paddling. Row 2: a silver arctic fish swimming. Row 3: a round baby seal swimming.
- **beach:** Row 1: a round friendly orange crab walking, big eyes. Row 2: a cute green baby sea turtle crawling. Row 3 is NOT a cycle but four different objects: orange starfish, pearly snail shell, pink scallop shell, cream sand dollar.
- **bugs:** Cute friendly insects walking. Row 1: a shiny red ladybug. Row 2: a jewel green beetle. Row 3: a round purple caterpillar-striped ant with big eyes.
- **butterflies:** Seen from directly above, head pointing UP, wings symmetrical. The four poses are wing beat phases from almost closed to fully open. Row 1: a blue butterfly. Row 2: an orange monarch-like butterfly. Row 3: a pink and yellow butterfly.
- **candies:** Glossy candies with clearly different shape AND color: red heart gummy; orange wrapped bonbon; yellow lemon drop star; green square jelly cube; blue round swirl lollipop head; purple faceted grape gem candy; pink frosted donut; round chocolate cookie with colorful chips; a rainbow swirl ball that sparkles.
- **critters:** Row 1: a cute gray mouse running, long tail. Row 2: a green frog hopping. Row 3: a yellow duckling waddling.
- **drums:** Toy drum kit parts, slightly high front view, sparkling: big red bass drum seen from the front; silver snare drum; orange small tom; teal big floor tom; golden hi-hat cymbal pair on a rod; large golden crash cymbal, tilted; purple bongo pair; wooden tambourine with jingles; two crossed drum sticks.
- **farm:** Trotting legs peek out from below the body. Row 1: a very fluffy round white sheep. Row 2: a very fluffy round dark charcoal sheep with golden bell. Row 3: a black and white border collie running.
- **flowers:** Nine different big blossoms seen from directly above, plump sculpted petals: white daisy, sunflower, red poppy, purple aster, blue cornflower, pink peony, orange gerbera, lilac anemone, yellow buttercup.
- **fruit:** Juicy fruit. Row 1 whole: watermelon, orange, strawberry. Row 2: a watermelon cut in half showing red flesh, an orange cut in half, a strawberry cut in half. Row 3: a pineapple, a kiwi cut in half, a round cartoon bomb with a lit fuse.
- **koi:** Plump elegant koi swimming, tail and body bending through the cycle. Row 1: white with red patches. Row 2: golden orange. Row 3: white with black and orange patches.
- **landmarks:** Twelve miniature toy models of world landmarks, front view, each standing on a tiny round grass or snow base: Eiffel Tower; Colosseum; Neuschwanstein castle; blue iceberg with a tiny penguin; red Japanese pagoda with cherry tree; Mayan step pyramid; Sugarloaf mountain with a palm; volcano mountain with waterfall and aurora ribbon; Egyptian pyramid with camel; Sydney Opera House; acacia tree with giraffe; Statue of Liberty.
- **leaves:** Nine different autumn leaves lying flat, seen from above, thick soft tactile look: red maple, orange maple, golden maple, brown oak, orange oak, yellow ginkgo, red round aspen, green-yellow birch, purple beech.
- **moles:** Whack-a-mole set. Row 1: the same cute chubby brown mole from the waist up, front view: smiling with raised paws; giggling with closed eyes; dizzy with swirly eyes and a small bump. Row 2: a golden sparkling mole with a tiny crown; a mole with a red racing helmet; a mole with a safety pot on its head. Row 3: a round mound of fresh dark soil with a hole in the middle, seen slightly from above; only the front rim of the same soil mound; a soft red and yellow toy mallet.
- **party:** Party objects. Row 1: one glossy PEARL WHITE inflated latex party balloon seen from the front with knot at the bottom and no string; one glossy PEARL WHITE heart shaped balloon with knot at the bottom; one polished silver foil five point star balloon. Row 2: a colorful striped beach ball; a shiny gold coin with a plain embossed star; a wrapped gift box with a ribbon bow seen from above. Row 3: a frosted cupcake with sprinkles; a wrapped striped candy; a round glazed donut with pink icing and sprinkles.
- **pinball:** Pinball parts seen from directly above. Row 1: round pinball bumper caps with a glowing ring: pink, turquoise, yellow. Row 2: a polished chrome steel ball; one long red pinball flipper lying exactly horizontal, round thick pivot at the left, thin tip at the right; a glowing star shaped target. Row 3: a glowing purple round bumper cap; a round orange lamp insert; a blue gem.
- **planets:** Charming stylized planets, perfectly round where they have no ring: glowing orange sun; small gray cratered moon; swirling yellow cream planet; green and blue earth-like planet; red dusty planet; giant striped caramel planet; ringed golden planet; ice-blue planet with a thin ring; deep violet planet with glowing swirls.
- **pond:** Pond things seen from directly above: big round green lily pad with a notch; smaller lily pad with a dew drop; two overlapping lily pads; pink open lotus flower; white open lotus flower; yellow water lily bud; blue dragonfly with open wings; a single floating pink petal; a little green frog sitting on a lily pad.
- **reef:** Exact side profile, facing RIGHT in every cell. Row 1: a friendly green sea turtle swimming. Row 2: a clownfish swimming. Row 3: a blue tang fish swimming.
- **robots:** Friendly retro toy boxing robots, front view, parts drawn separately. Row 1, glossy red robot: head with big round eyes and antenna; chest and shoulders without head and arms; one big round boxing glove fist. Row 2, glossy blue robot of a different design: head with a visor eye; chest and shoulders without head and arms; one big round boxing glove fist.
- **safari:** Exact side profile, facing RIGHT in every cell. Walk cycle poses: legs apart, legs passing, legs apart the other way, legs passing the other way. Row 1: a cute young gray elephant walking, trunk gently swinging. Row 2: a cute tall giraffe walking, whole neck and head inside the cell. Row 3: a cute plump zebra walking.
- **savanna:** Exact side profile, facing RIGHT in every cell. Row 1: a friendly young lion with a fluffy mane walking. Row 2: a pink flamingo in flight, neck stretched forward, legs trailing, wings up, level, down, level. Row 3 is NOT a cycle but four different treats: a bunch of fresh green acacia leaves; a half watermelon; a bunch of bananas; a small bundle of golden hay.
- **sport:** Toy sports set. Row 1: a white bowling pin with two red stripes standing upright, front view; a glossy swirled blue and violet bowling ball with three finger holes; a classic white and black soccer ball. Row 2, seen from directly above: a glossy red round air hockey mallet; a glossy blue round air hockey mallet; a flat glowing yellow hockey puck. Row 3: a fuzzy yellow-green tennis ball; a red rubber dog bone; a golden trophy cup.
- **ui:** Chunky game icons: golden trophy cup with a star; big golden star; royal crown; red heart; round alarm clock; open friendly cartoon hand in a white glove, palm forward; a pair of colorful sneaker footprints seen from above; party popper bursting confetti; round medal on a red ribbon.

## Backdrops

- **beach:** Clean warm golden beach sand with soft ripples, a few small shells and pebbles only at the bottom edge and corners. No water at all.
- **candy:** Pastel candy land table top: smooth mint and cream swirl surface, with lollipops, gumdrops, wafer sticks and frosting only around the edges.
- **carnival:** Golden hour funfair meadow in slight high angle view: striped tents, ferris wheel, bunting and warm lights along the top quarter; the lower three quarters are an empty soft green lawn. No holes, no characters.
- **deep:** Deep arctic water below a frozen lake: luminous teal to royal blue depth, soft light shafts, tiny bubbles, faint rocks far below.
- **forest:** Autumn forest floor: warm brown soft earth and moss, chunky stylized roots, acorns, small mushrooms and a few pebbles at the edges.
- **frost:** A window pane completely covered in thick white and pale blue frost: large elegant feathery ice fern crystals growing from all edges and corners, dense everywhere, opaque, evenly bright.
- **galaxy:** Dreamy spiral galaxy: glowing violet, magenta and teal nebula clouds with a bright golden core in the center, scattered stars, rich mid-tones, not black.
- **glade:** Enchanted forest glade at blue hour: huge friendly mossy trees framing left and right, glowing mushrooms, ferns, misty moonlit teal clearing in the middle, clearly visible mid-tones, not dark.
- **ice:** Smooth frozen lake ice filling the whole frame uniformly: pale cyan and white, soft inner glow, fine natural hairline veins and tiny trapped bubbles, a little powder snow. No holes, no big cracks, no edges.
- **lane:** Bowling lane seen from the player's end in one point perspective, lane centered and wide in the foreground, polished honey wood, glowing teal and pink side lights, cheerful retro alley, dark round pin deck opening at the far end. No pins, no ball.
- **lawn:** Plush soft green garden lawn with subtle mowing patterns and tiny clover, a low border of round bushes and stones only at the outer edge.
- **livingroom:** Cozy living room floor: warm honey wooden boards with a big round soft rug corner, a yarn ball, slippers and toy blocks only at the edges.
- **ocean_map:** Plain stylized ocean surface for a world map: smooth teal and blue water with very soft subtle waves, uniform across the whole frame, nothing else.
- **party:** Cheerful open sky for a balloon game: bright turquoise to soft peach sky with big fluffy sculpted clouds around the edges, tiny drifting confetti, open bright middle.
- **pasture:** Lush green pasture with tiny flowers. At the RIGHT edge a big wooden corral takes the right fifth of the frame: a chunky wooden fence runs from top to bottom with a wide open gateway in its vertical middle, golden straw inside.
- **picnic:** Picnic scene: red and white checkered cloth spread on grass covering most of the frame, folded corners, a few daisies, crumbs and a wicker basket corner at the edges.
- **pinball:** Outer space candy pinball table surface without any parts: deep violet and teal enamel playfield with soft painted planets, swirls and stars, glowing rounded chrome rails along the left, right and top edge.
- **pitch:** Toy-like soccer pitch filling the frame: plush striped green turf, crisp white lines, center circle and penalty boxes, a goal opening at the left and right edge, low colorful stadium boards around the rim.
- **pond:** Clear shallow garden pond bed seen through still water: smooth rounded teal, sand and slate stones, soft sand, a little water moss, gentle blue-green tint. Water surface itself is not visible.
- **reef:** Sunlit coral reef under water: chunky colorful corals, sea fans and anemones along the bottom and sides, light rays from above, clear bright turquoise open water in the large middle.
- **ring:** Toy boxing arena: ring with teal canvas floor in the lower part, chunky red, white and blue ropes and padded corner posts, blurred cheerful stadium lights and soft confetti behind.
- **rink:** Air hockey table filling the frame: glossy white and ice-blue surface with soft blue and red markings, center line and circle, chunky rounded rails, goal slots at the left and right.
- **savanna:** African savanna at golden hour, seen from standing height: the horizon lies at one third from the top, distant snow-capped mountain and soft peach and turquoise sky above, a few umbrella acacia trees along the horizon and at the far left and right edges. The lower two thirds are open, gently rolling golden-green grassland in calm clear mid-tones with a small blue waterhole at the right middle, some tufts of grass and rounded rocks only at the bottom corners. No people, no animals, no birds.
- **stage:** Colorful toy concert stage: big soft spotlights in magenta, amber and teal, speaker stacks at the sides, glossy empty stage floor in the lower half.
- **village:** Cozy snowy mountain village on a winter evening: warm glowing cottage windows, snowy pines, a frozen river, green aurora in a deep blue sky.

## Postcards

- **antarctica:** blue icebergs and snowy mountains in Antarctica, with small emperor penguins allowed.
- **australia:** Sydney Opera House and harbor, Australia.
- **brazil:** Sugarloaf mountain and the bay of Rio de Janeiro, Brazil.
- **egypt:** the pyramids of Giza and palm trees, Egypt.
- **germany:** Neuschwanstein castle in Bavaria, Germany.
- **iceland:** Kirkjufell mountain with waterfalls and aurora, Iceland.
- **japan:** Mount Fuji with a red pagoda and cherry blossoms, Japan.
- **kenya:** acacia savanna below Mount Kilimanjaro, Kenya, with small elephants allowed.
- **mexico:** the Chichen Itza pyramid in the jungle, Mexico.
- **paris:** Eiffel Tower and the Seine in Paris, France.
- **rome:** Colosseum in Rome, Italy.
- **usa:** Statue of Liberty and New York skyline, United States.
