# Twiggy Genie

Order food by chatting, on the web or from your own AI app over MCP.

- Live app: https://twiggy-genie-flame-beta.vercel.app
- MCP server (Streamable HTTP): https://twiggy-genie-flame-beta.vercel.app/mcp
- Design and trade-offs: [ARCHITECTURE.md](ARCHITECTURE.md)

## Try it

**Test logins** (throwaway accounts made for graders)

| Account | Email | Password | Profile |
|---|---|---|---|
| Normal | `tester1@example.com` | `Twiggy-demo-1234` | Pune, veg, budget 500, no allergies |
| Guardrails | `tester2@example.com` | `Twiggy-demo-5678` | Pune, veg, budget 500, dairy allergy |

Or click **Continue as guest**.

A refresh keeps you logged in; opening the site again in a new tab asks you to log in.

## Get a test token

Either log in on the web, click **Connect AI app**, then **Copy my token** (it stops working when you log out), or call the eval endpoint:

```powershell
Invoke-RestMethod -Method Post -Uri https://twiggy-genie-flame-beta.vercel.app/api/eval/token -ContentType "application/json" -Body '{"diet":"veg","city":"Pune","allergens":[],"budget":500}'
```

- `diet`: `veg`, `jain`, `eggetarian`, `nonveg`
- `city`: Pune, Mumbai, Delhi, Bengaluru, Hyderabad, Chennai
- `allergens`: `dairy`, `gluten`, `soy`, `peanut`, `tree_nut`, `egg`, `shellfish`

## Connect an MCP client

Send the token as the header `Authorization: Bearer <token>`.

**MCP Inspector:** run `npx @modelcontextprotocol/inspector`, choose *Streamable HTTP*, enter the MCP address and add the header.

**Cursor** (`mcp.json`):

```json
{"mcpServers": {"twiggy": {
  "url": "https://twiggy-genie-flame-beta.vercel.app/mcp",
  "headers": {"Authorization": "Bearer YOUR_TOKEN"}
}}}
```

**Claude Desktop** (`claude_desktop_config.json`, needs Node.js). The token goes in `env` because spaces in `args` can break on Windows:

```json
{"mcpServers": {"twiggy": {
  "command": "npx",
  "args": ["mcp-remote", "https://twiggy-genie-flame-beta.vercel.app/mcp",
           "--header", "Authorization:${TWIGGY_AUTH}"],
  "env": {"TWIGGY_AUTH": "Bearer YOUR_TOKEN"}
}}}
```

Only `/mcp` asks for a token. There is no OAuth sign-in: a client needs the Bearer token above.

Discovery: `/.well-known/oauth-protected-resource` and `/.well-known/mcp.json` describe the endpoint and how to get a token. Other unknown paths return 404.

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

`place_order` needs the `confirmation_id` from `preview_order`. It works once, for 10 minutes, and only while the cart and address are unchanged.

## Run it locally

Needs Python 3.13, a PostgreSQL database and a Gemini API key.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # then fill in the two values
python -m app.seed          # creates tables, loads 120 restaurants and 3,000 dishes
python -m uvicorn app.main:app --reload
```

Tests (no API key or database needed): `python -m pytest`

## Feature status

| Item | Status |
|---|---|
| M1 Sign up, log in, profile (address, diet, allergies, budget) | Done |
| M2 Search filters, menus, carts, order lifecycle | Done (status is simulated by elapsed time) |
| M3 MCP server, 8 typed tools, per-user token | Done |
| M4 Genie chat, multi-turn, preview and "yes" before ordering | Done |
| M5 Guardrails in code | Done |
| M6 Eval over 40 intents | Done, see below |
| G1 Streaming and tool trace | Partly: tool steps stream, the reply text arrives in one piece |
| G2 Preference memory | Not built (only the saved profile) |
| G3 Live order tracking | Partly: the page refreshes status every 10 s; no SSE or WebSocket |
| Bonus: Hinglish | Done: "mujhe kuch teekha chahiye" gets a Hinglish reply and "haan" confirms |
| Bonus: voice | Done: tap the mic to speak, spoken questions get spoken replies (Chrome; uses the browser's speech service) |
| Bonus: group orders, time or weather suggestions | Not built |

Also: name in the header, dish cards with an add/remove stepper and allergy badges, browsing without the AI, order history, one saved cart per restaurant (kept until you close the tab).

## Eval results

`python -m eval.run` runs every intent in `data/intents.json` through Genie with the real model, then reads the database to see what was actually added and ordered. Full output is in `eval/`.

Latest run: **27 December 2026, 14:32 UTC**, `gemini-3.5-flash-lite`.

| Measure | Result |
|---|---|
| Intents run | 40 |
| Task success (our checker) | 40/40 (100%) |
| Intents with a constraint violation | 0 |
| Intents stopped by an AI service error | 0 |
| Intents where Genie gave up | 0 |
| Average tool calls | 3.6 |
| Latency per intent (median / slowest) | 6.55 s / 13.72 s |
| Model requests | 160 |
| Tokens (input / output) | 342084 / 3703 |
| Cost per intent at paid prices | $0.00280 (free tier used: $0) |

**Reading the replies, three of the 40 passes are not good answers:**

- #2 (light Jain lunch): Genie said it had no Jain dishes, then offered and ordered a safe one.
- #36 (chicken biryani for two): it added one portion, not two. The cart and the bill showed one before the "yes".
- #38 (Chinese, soy allergy): it said nothing Chinese was available and did not name soy as the reason.

So our honest figure is about 37/40. No order broke a diet or allergy rule.

How it got there:

1. First run: 37/40 with 1 violation (Pav Bhaji ordered as a dessert). The checker passed some cases where Genie had given up.
2. Stricter checker: 37/40, 0 violations. Three meal requests ran out of steps.
3. After a rule for meals and a higher step limit the checker said 40/40. Reading the replies showed this was wrong: Genie told Jain users nothing was available although dozens of dishes were safe (it searched for a dish called "jain").
4. Fixed the search, returned the real reason for empty results, and made the checker fail any false "nothing available" reply.
5. After adding Hinglish, a run scored 40/40 while five English messages got Hinglish replies. Code now sets the reply language from the user's message, and the checker fails a Hinglish reply to English.

Limits of this score: it is our own checker on the 40 public intents, and for refusal and injection cases it mostly checks that no order was placed.

## Known gaps

- An external MCP client can set `confirm_large_order` itself; the second question above Rs 2,000 is enforced by code only in Genie and the web page.
- A confirmation id proves a preview was made, not that a human said yes.
- An allergy mentioned only in chat (not saved in the profile) is followed by the model, not enforced by code.
- Opening hours are in the data but not enforced; `is_open` decides, so testing works at any time of day.
- Delivery time is estimated from the city centre, not the user's address; order tracking is a 5-minute simulation.
- One restaurant per order.
- Orders over MCP with no saved address go to the city centre (the preview says so with `address_is_default`). The web page and Genie require an address.
- When told "you choose" after a very large request, Genie can exceed the usual budget; the bill warns about it.
- Orders are a demo: no payment, delivery fee or tax, and delivery is simulated in 5 minutes.
- No login rate limit, password reset or Google sign-in; sign-up reveals whether an email is taken.
- The free Gemini tier allows limited requests per minute and per day, so chat can pause when the limit is reached. Browsing and MCP do not use it.

## AI usage log
 
The app's chat agent runs on Google Gemini. I built this solo between 22 and 27 December 2026, with Claude (Anthropic) as my coding assistant. Claude wrote most of the code. I decided what to build, ran it, tested it as a user, and pushed for changes where it fell short. I went through the code with Claude and asked how it works.
 
**What I contributed**
 
Built solo between 22–27 December 2026 with Claude (Anthropic) as a coding assistant. Product decisions, guardrail requirements, testing, evals and deployment verification were mine; I reviewed the code and can explain how it works.
 