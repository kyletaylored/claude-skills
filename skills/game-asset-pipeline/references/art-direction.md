# Art direction interview

For a user who is not a designer. Ask 2 or 3 questions at a time, offer concrete choices, and always say which you would pick and why. Fill `art-pipeline/art-bible.md` as answers come in.

## Round 1: what the player sees

- Camera: top-down, isometric, third-person behind the character, side-on, first-person? How big is a character on screen (a thumb, a hand, half the screen)? Small on screen means silhouette and color matter, detail doesn't.
- Platform and engine: web, mobile, PC, console. This sets polygon and texture budgets.
- Mood in five words.

## Round 2: references

Ask for two or three games, films or toys whose look they like. If they have none, offer pairs and let them pick:

- Chunky toy-like (Fall Guys, Kirby) vs. stylized realistic (Fortnite, Overwatch)
- Smooth solid colors (painted vinyl) vs. painted texture (Sea of Thieves, WoW)
- Flat low-poly (Totally Accurate Battle Simulator, Monument Valley) vs. rounded

## Round 3: rules

- Rating and content limits (blood, horror, weapons?).
- Colors: overall palette, team or faction colors, and what the main floor or background color is (assets must contrast with it).
- Shape language: rounded, angular or mixed; head and hand size; how much surface detail.

## What makes AI 3D generation and rigging work

Steer the style toward these unless the user has a strong reason not to:

- Simple, solid forms; separated limbs; clear gaps between arms and body.
- 3 to 5 main colors, flat or softly shaded, no fine patterns or text.
- No long hair, capes, tails that touch the ground, thin spindly parts, or transparent and glowing volumes. If a design needs them, keep them short and chunky.
- Characters that share a body plan (same height and proportions) can share animations and swap armor and weapons.

## Spending credits where they show (from Tripo's own cookbook projects)

Decide per asset in the manifest whether it needs a generated model at all:

- **Generate** only what the player reads by its silhouette: characters, creatures, hero props, anything rigged or picked up.
- **Don't generate** flat or distant things (wall panels, floors, posters, far-off clutter). Use a primitive with a texture, a kit piece, or a free CC0 asset (Kenney, Poly Haven), and record its license in the manifest description.
- **Bundle** things that always appear together (a workbench with its tools on top) into one asset, instead of one per object.
- **One clean reference per model.** Never crop one object out of a scene image for image-to-3D; give each asset its own sheet.
- **Blockout first** for scenes: place grey boxes at the right sizes in the engine, agree the layout and camera, then replace boxes with approved models at a uniform scale.
- **Names**: asset ids read `category_thing` or `category_thing_variant` (`prop_wrench`, `mech_arm_damaged`), so files sort by kind.

## Output

1. 2 or 3 named directions in words with a recommendation.
2. After the user picks: the filled art bible, including the technical budget table and the acceptance checklist written for this game.
3. The prompt fields copied into `pipeline.json`:
   - `concept.style`: one sentence of positive style words (shapes, materials, lighting, proportions).
   - `concept.style_lock`: one sentence of everything to avoid.
   - `face_limits` per kind from the budget table.
