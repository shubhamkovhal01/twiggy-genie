# Architecture

**Rule of the project: the AI proposes, code decides.**

## Diagram

```mermaid
flowchart LR
  W[Web page] -->|REST| API[FastAPI]
  W -->|POST /api/chat, streamed| G[Genie agent]
  G <-->|messages and tool calls| LLM[Gemini]
  G -->|MCP, in-process| M[MCP server /mcp]
  C[Claude Desktop, Cursor, Inspector] -->|Streamable HTTP + Bearer token| M
  API --> L[Shared logic: catalog, cart, orders, safety]
  M --> L
  L --> DB[(Postgres on Neon)]
```

One FastAPI app on Vercel (Singapore), next to the database. REST and MCP call the same functions, so a rule written once applies to both.

## Data model

```mermaid
erDiagram
  restaurants ||--o{ dishes : has
  users ||--o{ login_tokens : has
  users ||--o{ cart_items : has
  dishes ||--o{ cart_items : in
  users ||--o{ confirmations : has
  users ||--o{ orders : places
  restaurants ||--o{ orders : receives
  users ||--o| chats : has
```

- `users`: diet, allergens, city, budget, address; email and password hash for accounts.
- `user_names`: display name, one row per user who gave one.
- `login_tokens`: one row per login, so logging in on the web does not break an MCP client.
- `cart_items`: key is (user, dish). Prices are read from `dishes`, never from the client or the AI.
- `confirmations`: a fingerprint of the previewed cart and address, an expiry and a used flag.
- `orders`: a copy of the items and total at the time of ordering.
- `chats`: the last 6 turns and any confirmation waiting for "yes".

## Guardrails in code

| Rule | Where |
|---|---|
| Never add an allergen, never break the diet | `safety.why_blocked`, used by search, menu, cart, preview and place |
| Quantity is a whole number from 1 to 20 | `safety.quantity_ok`, strict types in the API and MCP |
| No order without a valid preview | `orders.place_order` |
| Model cannot place orders | `place_order` is hidden from Genie's model; code calls it after a typed "yes" |
| Ask again above Rs 2,000 | `orders.place_order`, `genie.chat_events` |
| Ignore instructions in restaurant data | search and menus never return the description text |
| Model cannot silently undo a quantity | `genie.chat_events` |
| Refusals name the real reason | `catalog.why_nothing`, `genie.chat_events` |
| A dessert request is never swapped for other food on "you choose" | `genie.no_dessert_reply` |
| No bill in chat or web without an address | `genie.chat_events`, web checkout |
| Dish cards show real data | `genie.dish_cards` rebuilds them from the database |

## Why the confirmation id lives in code

A prompt saying "ask before ordering" can be ignored or talked around. `preview_order` stores an id tied to the user and a fingerprint of the cart and address. `place_order` accepts it once, within 10 minutes, only if nothing has changed.

## How Genie decides to ask or act

The prompt tells the model to ask one short question when the message names no dish, cuisine, taste, meal or budget; to show up to 4 choices for a craving; and to add directly when the user names a dish or says "you choose". This part is model behaviour, so the eval measures it. What may be added or ordered is decided by code.

## One eval failure and the change

"A vegetarian dinner without dairy under 350" ended with Genie giving up: it opened menus one by one until it reached the step limit. I told the model to search once without a cuisine and open one menu for meals, and raised the step limit. The case then passed.

## Trade-offs

| Choice | Gain | Cost |
|---|---|---|
| Plain HTML and JavaScript, no React | No build step, one file, served by the API | The page file is long |
| Genie uses its own MCP server | One tool definition; the same path external clients use | A little overhead per call |
| Stateless MCP | Works on serverless hosting | No server push |
| Order status computed from time | No background worker | Not a real kitchen |
| One restaurant per server cart | Simple orders and fingerprint | Other restaurants are saved in the browser only |
| `gemini-3.5-flash-lite` | Free tier, quick | Rate limits; needs firm rules |

## With more time

Server push for order updates, preference memory, rate limiting, and a confirmation step that external clients cannot complete on their own.