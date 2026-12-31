# Hex color on Item Attribute values

**Intent:** let an Item Attribute be marked as a color, and store a hex code
for each of its values (e.g. RAL 9016 → `#F1F0EA`).

## Behaviour

- **Is Color** checkbox on Item Attribute, hidden for numeric attributes. The
  user ticks it; nothing is detected from the attribute's name.
- **Color** column on the attribute's values, shown only when Is Color is
  ticked. Color picker, or type/paste a hex code.
- Optional: values without a color stay valid.
- On save, a value that is not a valid hex code is rejected with a message
  naming the row. `F1F0EA` and `#fff` are accepted and stored as `#F1F0EA`
  and `#FFFFFF`.
- Unticking Is Color hides the colors but keeps them.

**Non-goals:** showing the color on Sales Orders, the Variant Creation Tool or
print formats; changing items, variants or orders.

## Approaches

1. **Fields on Item Attribute and its values (picked).** Each color is stored
   once, next to the value it describes, and ships as fixtures like the app's
   other fields.
2. A separate Color master linked from each value: a second list to maintain.
3. Detecting color attributes by name, as the app does for "powder": breaks
   when an attribute is named differently.

## Parts

- `fixtures/custom_field.json`, `hooks.py`: `Item Attribute-is_color` (Check)
  and `Item Attribute Value-hex_color` (Color).
- `item_attribute.py`: normalises and validates on `validate`.
- `public/js/item_attribute.js`: toggles the column, normalises typed codes.
