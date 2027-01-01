# Beach house heating

How we want the beach house heated. [`hvac-spec.md`](hvac-spec.md) covers the
main house.

Two Nest thermostats, Upstairs and Downstairs, run the baseboard heat. Four
ductless heads do the cooling.

These are goals, not limits to hold to the degree.

- **Empty house: around 60°F.** Warm enough not to freeze and to heat back up
  without a long wait, cool enough to save money.
- **Eco is for when nobody is booked.**
- **Auto away stays off.** It only works for us, not for guests, and we're never
  away long enough for it to pay off.
- **Ductless heads are off when it's cold out.**

picklehome only reads the Nest thermostats. Change them in the Google Home app.

If a thermostat is set well above the room but isn't heating, it's probably in
eco. Check the app before treating it as broken heat. See "Findings" in
[`nest/README.md`](../../nest/README.md).
