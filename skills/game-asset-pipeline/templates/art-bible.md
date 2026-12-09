# Art Bible

Status: draft
<!-- Change to "Status: approved" once the user signs off. The pipeline will not generate concept art before that. -->

## 1. The game in one paragraph

What it is, who plays it, the camera (top-down, third-person, side-on, first-person) and how far away the camera usually is from characters. The camera distance decides how much detail is worth paying for.

## 2. Look and feel

- **Three reference games or films** the look should feel like, and one thing to take from each:
- **Five adjectives** (for example: chunky, cheerful, toy-like, readable, warm):
- **Things to avoid**:

## 3. Shape language

How things are built: rounded or angular, proportions (big heads and hands? realistic?), how much surface detail. Simple shapes generate and rig far more reliably than thin, spiky or fluttering ones.

## 4. Color

- Overall palette and value contrast against the main floor/background color:
- Colors per faction or team:
- Number of main colors per asset (3 to 5 keeps things readable):

## 5. Technical budget

| Kind | Face limit | Texture size | Rigged? | Tier |
|---|---|---|---|---|
| Player characters | | | | |
| Common enemies | | | | |
| Bosses | | | | |
| Props | | | | |
| Weapons | | | | |

## 6. Content rules

Rating, and what must never appear (blood, text, logos, real brands...).

## 7. Acceptance checklist

Each concept sheet must pass these before it is approved:

1. Reads clearly as a silhouette at the size it appears in the game.
2. Uses the agreed palette and stands out from the floor/background.
3. Could be built from simple shapes; no long cloth, hair or thin dangling parts.
4. Whole subject visible, plain background, nothing from the content rules.

## 8. Prompt fields (copy into art-pipeline/pipeline.json)

- `concept.style`: the positive style words every prompt shares.
- `concept.style_lock`: everything to avoid, as one sentence.
