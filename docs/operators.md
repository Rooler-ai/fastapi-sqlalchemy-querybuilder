# Operator reference

## Wire format

Filters travel as a **single JSON object**, `{field: {operator: value}}`:

```json
{ "status": { "$eq": "active" }, "age": { "$gte": 18 } }
```

- Multiple top-level fields are combined with **AND**.
- A **dot** denotes relationship traversal: `"organization.name"`,
  `"organization.region.name"`.
- Group with `$and` / `$or`:

```json
{
  "$and": [
    { "status": { "$in": ["active", "pending"] } },
    { "$or": [
        { "organization.name": { "$contains": "acme" } },
        { "username": { "$startswith": "admin-" } }
    ]}
  ]
}
```

One field may carry several operators (a range):

```json
{ "created_at": { "$gte": "2024-01-01", "$lt": "2025-01-01" } }
```

## Operators

### Comparison

| Operator | Meaning | Allowed column types |
|---|---|---|
| `$eq` | equals (case-insensitive for strings/enums) | all |
| `$ne` | not equals | all |
| `$gt` `$gte` `$lt` `$lte` | ordering | numeric, date/datetime |
| `$in` | value in list | all |
| `$nin` | value not in list | all |

### String

| Operator | Meaning | Allowed column types |
|---|---|---|
| `$contains` | case-insensitive substring | string, enum |
| `$ncontains` | does not contain | string, enum |
| `$startswith` | prefix | string, enum |
| `$endswith` | suffix | string, enum |

### Null

| Operator | Meaning | Allowed column types |
|---|---|---|
| `$isnull` | `IS NULL` | all |
| `$isnotnull` | `IS NOT NULL` | all |

### Logical

| Operator | Meaning |
|---|---|
| `$and` | all sub-conditions true |
| `$or` | any sub-condition true |

## Allowed operators per column type

An operator that does not apply to a column's type is rejected with a generic
400 — this closes the "probe an unknown column with `$contains`" surface.

| Column type | Allowed operators |
|---|---|
| string / enum | `$eq` `$ne` `$in` `$nin` · `$contains` `$ncontains` `$startswith` `$endswith` · `$isnull` `$isnotnull` |
| numeric (int/float/Decimal) | `$eq` `$ne` `$gt` `$gte` `$lt` `$lte` `$in` `$nin` · `$isnull` `$isnotnull` |
| date / datetime | `$eq` `$ne` `$gt` `$gte` `$lt` `$lte` `$in` `$nin` · `$isnull` `$isnotnull` |
| boolean | `$eq` `$ne` · `$isnull` `$isnotnull` |

`$isnull` / `$isnotnull` are allowed on every type. On a **relationship** path,
`$isnull` means *"has a related row whose column is null"* — see
[Guide → Relationships](guide.md#relationships-exists).

## Case sensitivity

String and enum comparisons (`$eq`, `$ne`, `$in`, `$nin`, and the `$contains`
family) are **case-insensitive by default**. Pass `case_sensitive=true` for
exact, case-sensitive comparison.

## Enums

You filter by the enum's **value**, regardless of how SQLAlchemy stores it.
`{"status": {"$eq": "active"}}` resolves `"active"` to the matching member and
compares natively (so it works even when the member *name* differs from its
value, e.g. `ACCOUNT_SETUP = "accountsetup"`). Enum columns are cast to text only
in the rare raw-`Enum("a","b")` case (no Python enum class).

## Dates

A **date-only** string (`"2024-01-15"`) on a `DateTime` column expands to the full
day:

- `$eq` → `>= 2024-01-15 00:00` AND `< 2024-01-16 00:00`
- `$gte` / `$lt` / … shift to the correct day boundary.

A full datetime (`"2024-01-15T10:30:00"`, space form, or trailing `Z`) is used
as-is. There is no separate `$between` operator — express a range with
`{"$gte": start, "$lt": end}`.

## Removed from the fork

- The implicit `$eq: "" → IS NULL` transform (empty string ≠ NULL; use `$isnull`).
- `$isanyof` (use `$in`), and `$isempty` / `$isnotempty` (renamed `$isnull` / `$isnotnull`).
