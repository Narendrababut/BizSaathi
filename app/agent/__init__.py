"""The shop assistant: one box where the owner types or says what they want ("Bought 3 R32 cylinders from Godrej at
41,536", "How much does Ravi owe?"). Claude picks a tool; tools are the app's own engine functions.

- `tools.py`: the tool list and Toolbox (scoped to one business). Read-only tools answer at once. Tools that would
  save, change or send anything only make a Proposal; nothing changes until the owner presses the confirm button on
  the card (invariant 9 and the Business OS "always approval" list).
- `assistant.py`: ask() = one question -> Answer(text, proposals). Channel-free (no web or WhatsApp code), so later
  channels (scheduled morning checks, WhatsApp chat, shop memory) can call the same function and tools.
"""
