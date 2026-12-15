# Power BI build guide: NYC flight delays 2013

Goal: one-page dashboard, built in about 2 hours, that answers *which hours, airlines and airports to avoid*, with slicers that filter every chart. Install **Power BI Desktop** (free, Microsoft Store) first.

All tables are in `powerbi/data/` and were computed from the raw CSV with `make_powerbi_tables.py`. They reconcile to the SQL results: 327,346 flights, 24.47% delayed.

## 1. Load data (10 min)
Home > Get data > Text/CSV. Load these two, choose **Load** (no transforms needed):
- `delay_facts.csv` (28,006 rows; grain = airline x origin x month x weekday x hour; columns `flights`, `delayed`)
- `cascade_by_origin.csv` (6 rows: origin x previous-leg status; columns `next_legs`, `next_late`)

Optional, not needed for the page below: `kpis.csv`, `airline_summary.csv` (use it to check your measures).

Create one relationship so the origin slicer also filters the cascade chart: Model view, `cascade_by_origin[origin]` to `delay_facts[origin]`, cardinality **Many to many**, cross-filter direction **Single (delay_facts filters cascade_by_origin)**. Delete any relationship Power BI auto-creates between other columns.

## 2. Fix the model (10 min)
In **Data view** select a column > Column tools:
- `delay_facts[month_name]` > Sort by column > `month_num`
- `delay_facts[weekday]` > Sort by column > `iso_weekday`
- `delay_facts[flights]`, `[delayed]`: Summarization = Don't summarize (you will use measures)
- Hide `month_num`, `iso_weekday` from report view.

## 3. Measures (20 min)
Modeling > New measure. Put them in `delay_facts`.

```DAX
Total Flights = SUM ( delay_facts[flights] )

Delayed Flights = SUM ( delay_facts[delayed] )

Delay Rate = DIVIDE ( [Delayed Flights], [Total Flights] )

Network Delay Rate =
CALCULATE ( [Delay Rate], REMOVEFILTERS ( delay_facts ) )

Gap vs Network (pts) = ( [Delay Rate] - [Network Delay Rate] ) * 100

-- 95% Wilson interval (same formula as the SQL)
CI Low =
VAR n = [Total Flights]
VAR p = [Delay Rate]
VAR z = 1.96
RETURN
    DIVIDE (
        p + z ^ 2 / ( 2 * n ) - z * SQRT ( p * ( 1 - p ) / n + z ^ 2 / ( 4 * n ^ 2 ) ),
        1 + z ^ 2 / n
    )

CI High =
VAR n = [Total Flights]
VAR p = [Delay Rate]
VAR z = 1.96
RETURN
    DIVIDE (
        p + z ^ 2 / ( 2 * n ) + z * SQRT ( p * ( 1 - p ) / n + z ^ 2 / ( 4 * n ^ 2 ) ),
        1 + z ^ 2 / n
    )

Err Lower = [Delay Rate] - [CI Low]
Err Upper = [CI High] - [Delay Rate]

-- Cascade (from cascade_by_origin; counts, so rates are computed here and respond to the origin slicer)
Cascade Rate = DIVIDE ( SUM ( cascade_by_origin[next_late] ), SUM ( cascade_by_origin[next_legs] ) )

Next Late After Late =
DIVIDE (
    CALCULATE ( SUM ( cascade_by_origin[next_late] ), cascade_by_origin[previous_leg] = "Previous leg arrived 15+ min late" ),
    CALCULATE ( SUM ( cascade_by_origin[next_legs] ), cascade_by_origin[previous_leg] = "Previous leg arrived 15+ min late" )
)

Next Late After OnTime =
DIVIDE (
    CALCULATE ( SUM ( cascade_by_origin[next_late] ), cascade_by_origin[previous_leg] = "Previous leg on time" ),
    CALCULATE ( SUM ( cascade_by_origin[next_legs] ), cascade_by_origin[previous_leg] = "Previous leg on time" )
)

Cascade Multiple = DIVIDE ( [Next Late After Late], [Next Late After OnTime] )
```

**Check before building visuals.** Put `Total Flights` and `Delay Rate` in a card with no filters. You must see **327,346** and **24.47%**. If not, stop and fix the model. Then compare the airline table to `airline_summary.csv`.

Format `Delay Rate`, `CI Low/High`, `Network Delay Rate`, `Next Late ...` as Percentage, 1 decimal. `Cascade Multiple` as Decimal, 1 place with suffix "x".

## 4. Page layout (60 min)
Canvas 16:9. Palette: blue `#1F5FA8` for normal, orange `#C2410C` only for the key warning, grey `#8A8F98` for context.

| Zone | Visual | Fields | Notes |
|---|---|---|---|
| Top-left | Title text box | "NYC flights 2013: when and with whom delays happen" | Subtitle: "327,346 flights; delayed = arrival 15+ min late" |
| Top row | 3 cards | `Total Flights`; `Delay Rate`; `Cascade Multiple` | Label the third "Late in, late out (x as likely)" |
| Left | Clustered column | Axis `hour`; Values `Delay Rate` | Title: "Delays build up through the day". Add constant line at `Network Delay Rate` (Analytics pane). |
| Middle | Matrix heatmap | Rows `weekday`; Columns `hour`; Values `Delay Rate` | Conditional formatting > Background color > Gradient (white to orange). Turn off totals. |
| Right | Clustered bar | Axis `airline`; Values `Delay Rate` | Sort descending. **Visual filter: `Total Flights` is at least 1000.** Analytics pane > Error bars > Upper bound `Err Upper`, Lower bound `Err Lower`. Title: "Airlines differ, within limits". |
| Bottom-left | Clustered column | Axis `previous_leg`; Values `Cascade Rate` | From `cascade_by_origin`. Data labels on. Title: "A late arrival predicts a late departure". |
| Bottom-right | Line | Axis `month_name`; Values `Delay Rate` | Title: "Worst: December; best: September" (confirm on screen first). |
| Side | 2 slicers | `origin` (buttons); `weekday` (optional) | The cascade visuals respond through the relationship above. |
| Bottom strip | Text box | Definitions + limitation | See below |

Footer text (copy exactly): "Delayed = arrival 15+ minutes late. Rates use flights with a recorded arrival. Source: nycflights13 (US BTS), 2013, EWR/JFK/LGA only. Observational: airlines fly different routes and times, so airline gaps are not causal."

## 5. Quality checklist (15 min)
- [ ] Card totals match: 327,346 and 24.47%.
- [ ] Origin slicer on EWR: delay rate matches `origin_summary.csv` (EWR 26.3%).
- [ ] Airline chart hides carriers with fewer than 1,000 flights.
- [ ] With EWR selected the cascade bars read about 68.8% and 29.4% (card 2.34); with nothing selected 62.8% and 22.9% (card 2.74).
- [ ] Every chart title says the finding; axis titles and % formats set.
- [ ] No red/green only encoding; works in greyscale.
- [ ] Hover tooltips show Total Flights as well as rate.

## 6. Finish and publish (15 min)
1. File > Save as `powerbi/nyc-flight-delays.pbix`.
2. Export an image: File > Export > or screenshot at 100% zoom to `docs/powerbi_dashboard.png`.
3. Tell Claude: "dashboard built". Claude will check the screenshot against the SQL numbers, add it to the README and push it.
4. Only then add "Power BI" to the résumé skills and project bullet.

## 7. Be ready to explain (interview)
- Why one fact table of counts and DAX rates instead of averaging averages? (Averaging pre-computed rates gives the wrong number when groups differ in size.)
- What does the interval on the airline chart mean, and why drop carriers under 1,000 flights?
- Why can't the dashboard say *why* delays happen? (No cause or weather data; observational.)
- What would you add? (Weather join, a causal check by route and hour, more years.)
