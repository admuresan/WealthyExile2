# Wealthy Exile 2

Local wealth tracker for Path of Exile 2. It reads the public trade listings for one account, prices those items with poe.ninja, and shows how that listed wealth changes over time.

The app runs on your machine at [http://127.0.0.1:6012](http://127.0.0.1:6012). It is a fan-made tool and is not affiliated with Grinding Gear Games or poe.ninja.

## Set up on a new machine

You need Python 3.10 or newer and a terminal. Install Python from [python.org](https://www.python.org/downloads/) if it is not already on the computer. On Windows, tick **Add python.exe to PATH** during install.

Clone or copy this project folder, then open a terminal in that folder.

### Windows

```bat
python -m venv venv
venv\Scripts\pip install -r requirements.txt
venv\Scripts\python launch_dev.py
```

If `python` is not found, try `py -3` in place of `python` for the first command.

### macOS

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python launch_dev.py
```

### Linux

Install Python 3 and the venv package if your distribution splits them out. On Debian or Ubuntu that is usually:

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip
```

Then:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python launch_dev.py
```

After the server starts, open [http://127.0.0.1:6012](http://127.0.0.1:6012). On first load the account and league fields are empty. A new browser starts with the default ignore rules and a 6-hour pricing update frequency. Enter the account name exactly as it appears on the trade site, including the `#tag`, choose the league, save, then run a full scan.

poe.ninja prices, league lists, trade filters, and rate-limit state stay in the local `cache/` folder. Account settings, ignore rules, listings, matched wealth, snapshots, manuals, and overrides stay in this browser. The `cache/` folder is git-ignored.

## Host on the BlackGrid server

From this project folder:

```bash
bash deploy.sh
```

The script copies the app to `/BlackGrid/wealthyexile2` on the home server, keeps shared market cache files, installs a systemd service, and starts the tracker on port **6012**. After it is registered in AppManager, open [http://192.168.2.86/wealthyexile2/](http://192.168.2.86/wealthyexile2/). Each browser keeps its own stash data.

## Make your tabs visible

The scanner can only see items that the official trade site already shows as public listings for your account.

1. In Path of Exile 2, open your stash.
2. For each regular stash tab you want tracked, mark that tab **Public**. A private tab stays hidden from the trade site and from this app.
3. Put the items you want valued in those public tabs. Priced and unpriced public listings are both collected.
4. Wait for the trade site to index the new listings, then run **Scan listings**.

Merchant tabs are listed automatically. You do not need to mark a merchant tab public for those listings to appear on the trade site.

If a tab is missing after a scan, check that it is public, that the account name and league match the trade site, and that the trade site has had time to index the listings.

## Ideal usage

Keep the number of public listed tabs small. A full scan has to rediscover every public listing, and that work grows quickly as the listed count grows.

1. Mark only the tabs you actually want tracked as public.
2. Run **Scan listings** or **Scan and match** once at the start. Hover those buttons for the same warning: they are long processes and belong at the beginning.
3. After that first full scan, use **Update** about once a day, or after a listing, reprice, or sale. Update looks at recent listings and rechecks the ids already stored, so it is the preferred follow-up.
4. Prices refresh automatically on the Settings interval while the app is running. The default is every 6 hours. Use **Refresh prices** when you want a sooner update. That step does not rescan listings. If item values change, Snapshots shows a Pricing update with the items whose prices moved.
5. Run another full scan only when you make new tabs public, or when the last scan is older than the trade site’s longest listed-time filter.

## What the app does

- **Scan listings** searches the trade site for every public listing posted by the saved account, including unpriced items, and discovers tab names from those listings.
- **Update** refreshes listings from the time since the last scan, then rechecks cached listing ids that were not in that recent search, starting with the highest current total value. If the trade site marks a rechecked listing gone, Update removes it. Ignore rules in Settings drop matching listings from the scan and skip rechecking them.
- Each Stash and Unpriced item has a refresh icon. That icon fetches the listing ids already stored for that display row and does not search. Combined rows refresh every id in the group. Each stash tab has a refresh button that fetches every stored listing currently in that tab. Hover the tab refresh button: new stacks in the tab will not show up until Update.
- **Ignore listings** in Settings starts with default rules for Waystones, Skill Gems at gem level 19 or lower, Support Gems, non-unique Tablets, Ultimatum Keys, and Baryas. You can add or remove rules that start with a trade-site category, including Any, then optional filters such as rarity, name, base type, level, and item level. Saved changes stay with this browser's settings and are not replaced later.
- **Refresh prices** downloads current poe.ninja values. Catalog overrides stay in place. The same download also runs automatically on the Settings interval, which starts at 6 hours. When item values change, the app stores a Pricing update snapshot.
- **Scan and match** runs a full listing scan, refreshes prices if they are missing or older than the saved pricing frequency, matches items by name, and stores a snapshot.
- The Stash view shows tracked wealth, a resizable wealth-over-time chart, a rates table, a currency converter, a category breakdown, tab checkboxes, and a sortable item table. Each category and tab total shows the computed value, then the if-sold listed total in brackets. Breakdown groups wealth by item family and shows an item icon for each family. Armour pieces are combined, weapons are combined, and rings, amulets, and belts are combined as Jewelry. Flasks include charms, and gems are one group. Currency, omens, jewels, and tablets stay separate. Map fragments include pinnacle invites, logbooks, and other map items except tablets. Everything else is grouped as Other with a question mark icon. The list uses as many columns as fit the current size. Until you resize it, Breakdown takes half of the stash header. Drag the breakdown bottom-left corner to resize it; the size is kept after reload. Breakdown uses a stored trade category when the listing has one. Trade fetches do not include that category, so an uncategorized listing then uses the official trade item catalog and an exact base-type match. If the catalog has no match, it uses the matched poe.ninja category. If all of those are missing, the item goes to Other. Click a category in Breakdown to filter the item table to that category; click it again to clear the filter. The side panel tab list stays grouped by tab. Unpriced items appear at the bottom of the stash table with Price and Total shown as null, and they do not add to the wealth total. The solid chart line is computed wealth. The dotted line is the if-sold listed total. Identical stackable listings with the same name and unit value, and uniques with the same name and unit value, appear as one row with the combined quantity and total. Rare and magic items stay separate. The saved listings stay as separate items. Click an item on Stash, Snapshots, Prices, or Unpriced to open a popup. A combined unique opens tabs for each original unique, and each tab keeps that item's own stats. Opening the popup loads the first unique; switching tabs loads that unique if its listing details are not already stored. The refresh icon in front of an item fetches the listing ids already stored for that display row and does not search. The top of the popup is a category card: equipment-style items show properties, affixes, and any granted skill, gems show level and skill text, and currency describes what the item does. Details at the bottom expands extra metadata. If poedb has a Path of Exile 2 page for that specific item, poedb info sits on the right of the Details header and opens that page. Clicking the rest of the Details header still expands or collapses Details. If the stored listing is missing those card fields, the popup fetches that listing by id and does not search. Price check on an open popup searches general listings for similar items. Each result card shows the listed amount and the listed currency icon on the right, plus any granted skill the listing provides.
- Min unit and Min total hide items below the amount you enter, converting through Chaos, Exalted, or Divine.
- Snapshots compare the selected scan with the previous one. Listing snapshots are labeled by age. Price refreshes appear as Pricing update. The summary shows the time between those snapshots, the wealth change, and the divine per hour that change represents. A listing snapshot lists items that were lost or gained, including unpriced items. A Pricing update also lists items whose prices changed. If an unpriced item has a listing price, that listed value is shown in the change. The app keeps the 10 most recent listing snapshots and the 10 most recent pricing updates.
- Prices shows poe.ninja values by category. You can save an override in Exalted, Chaos, or Divine.
- Unpriced holds items with no ninja match, usually rares. You can save a manual price in Exalted, Chaos, or Divine. Those same items also appear at the bottom of the Stash table with a null price.
- Help opens a small menu. **Tutorial** walks through the page, including the item popup and Price check. **Readme** opens this document.

## How listing ids are collected

The trade search API returns at most 100 listing ids per query and does not paginate. A full scan therefore:

1. Searches the account’s public listings once and reads the full total from that first call.
2. Keeps that exist total for the rest of the scan. Later split queries do not change it.
3. If the total is over 100, searches priced listings and unpriced listings separately.
4. If a priced or unpriced group has more than 100 listings, repeats that same search. Each repeat returns another random set of up to 100 ids.
5. Keeps drawing until every listing in that group has been seen. Ignored listing ids still count as found during that discovery, so the scan does not keep searching for items it will drop.
6. Fetches newly discovered ids in batches of 10. Ignored listings are removed before the scan writes the browser cache.

Those searches are random draws, so later searches often rediscover ids that were already collected. The more listings a priced or unpriced group holds, the more repeated searches it takes to see the last missing ids. That is why a larger public stash makes a full scan slower, and why the slowdown is worse than a simple “one request per 100 items” count.

The app waits about 11 seconds between searches and about 6 seconds between fetches, and it follows the live trade-site rate-limit headers. If the site asks for a longer wait, the scan pauses and the status line shows the countdown. After the first search returns, the status line shows how many listings exist, how many have been found, how many were ignored, the percent complete, and the ETA. The exist total is the full count from that first search and does not change while the scan splits into later queries.

Update avoids that full rediscovery. It first drops stored listings that match the current ignore filters, then uses the smallest listed-time filter that still covers the time since the last scan, then fetches cached ids the recent search did not return. Those existing ids are checked from highest current total value to lowest, so the largest wealth changes show up first. While that existing-id fetch runs, the line under the status says Checking on x of y existing items. Purged ids are not fetched again. A fetch that comes back missing or marked gone removes that listing.

## Limitations

- Only public trade listings are collected. Private stash tabs, and items that are not listed, stay hidden.
- A newly public tab appears only after the trade site indexes it.
- Trade search returns 100 ids at a time, so large public accounts need many repeated searches.
- Full scans are long. Rate-limit waits can make them longer than the table below.
- poe.ninja prices cover catalog items. Rares and other unmatched items need a manual price if they should count toward wealth.
- The app tracks listed wealth for one saved account and league at a time, in the browser that saved them.
- A different browser, or a cleared browser store, starts with the default ignore rules and needs its own scan.
- Scan requests use a 30-second timeout. A stopped or failed scan keeps the listings already fetched.

## Approximate full-scan time

These times are for a full listing scan. They assume listings are split between priced and unpriced groups, about 11 seconds between searches, and about 6 seconds between 10-id fetches. They do not include extra rate-limit holds. If most listings sit in one group, expect the longer time in the last column.

| Listed items | Typical full scan | If one group holds most listings |
| ---: | ---: | ---: |
| 100 | about 2 minutes | about 2 minutes |
| 200 | about 3 minutes | about 4 minutes |
| 300 | about 6 minutes | about 7 minutes |
| 400 | about 8 minutes | about 9 minutes |
| 500 | about 10 minutes | about 11 minutes |
| 600 | about 12 minutes | about 14 minutes |
| 700 | about 15 minutes | about 16 minutes |
| 800 | about 17 minutes | about 19 minutes |
| 900 | about 20 minutes | about 21 minutes |
| 1000 | about 22 minutes | about 24 minutes |

A daily **Update** after the first full scan is usually much shorter, because it searches a recent time window and then rechecks the ids already stored.

## Notes

- Click an item name on Stash, Snapshots, Prices, or Unpriced to open its popup. Details expands the metadata that is not already on the main card. When a specific Path of Exile 2 poedb page exists for that item, poedb info sits on the right of the Details header. Clicking the rest of that header still expands or collapses Details. Clicking poedb info opens the item page. Scan, Update, and listing refresh store the popup fields with each listing. Opening an item uses that stored data and fetches the listing by id only when those fields are missing. Opening the popup does not search the trade site. Scan listings, Update, and Scan and match search this account. Price check on an open item popup searches general listings instead. The first Price check press lets you tick the stats you care about and set optional min and max values. A granted skill is listed with those stats and starts unchecked. Unique items also show a checkbox next to the unique name, selected by default, so the search includes that name. Press Price check again to search, and press it again after changing those filters to refresh. The X button next to Price check leaves price-check mode and returns to the regular item card. The side modal header says Showing top 5 of X results and lists those listings with their mods. Each result card shows the listed amount and the listed currency icon on the right, plus any granted skill the listing provides. Those results last only while you are looking them up. After Price check is open, close the item popup or the results with the X in the top corner. The square icon with an outward line on the right of the results header opens the same search on the Path of Exile 2 trade site.
- Price overrides on the Prices tab stay in place when poe.ninja values refresh.
- Displayed numbers use at most 1 decimal place.
- Drag the chart corner to resize it. The size is kept in this browser after reload. Until you resize it, the chart fills down to the bottom of the converter. Hover a point to see computed and listed-sale wealth at that snapshot. The selector under the chart always shows the full snapshot range. By default every snapshot is selected. Drag the handles to filter which times the chart plots, or extend the selection again.
- The chart stays on the left. The wealth header, currency selector, and wealth amounts sit on one line above the chart. The rates table sits on the right, and the converter sits under the rates table.
- Drag the breakdown bottom-left corner to resize it. Until you resize it, Breakdown takes half of the stash header. The wealth panel and Breakdown always fill that width together: making the wealth chart wider makes Breakdown narrower, and making Breakdown wider makes the wealth panel narrower. The category list uses as many columns as fit, and the columns stay compact so the icons do not spread out. League crafting currencies, including hides such as Incurable Hide, stay in Currency. Armour uses the Cloak of Flame icon.
- Rates is a matrix with EX, EX-II, EX-III, C, C-II, and C-III on the side, and EX-II, EX-III, C, C-II, C-III, and D on the top. The empty EX column and empty D row are omitted. Only the upper half is filled, and the numbers have no currency suffix. Drag the bottom-left corner of the rates table to resize it; the text resizes to fill the cells, and the size is kept after reload. Hover a rates cell to highlight its row and column in light green and mark that cell with a border. II is the Greater orb and III is the Perfect orb. Convert turns a typed amount from one of those currencies into another.
- Delete on the Snapshots tab removes that snapshot and restores the previous remaining scan if that snapshot was the latest one.
- Snapshot history keeps 10 listing snapshots and 10 pricing updates. Older snapshots are dropped, and current listed items stay in the stash even if they last changed earlier.
- Settings has Clear cache, which removes this browser's saved snapshots, listing ids, and matched scan data. Account settings, ignore rules, pricing frequency, prices, manuals, and overrides stay in place.
- Settings has Pricing update frequency, in hours. The default is 6. Save settings after changing it. The automatic poe.ninja refresh waits that long between downloads.
- Settings also has Ignore listings. A new browser starts with default rules for Waystones, Skill Gems at gem level 19 or lower, Support Gems, non-unique Tablets, Ultimatum Keys, and Baryas. Add or remove a rule with a trade-site category, including Any, then optional filters such as rarity, name, base type, level, item level, and gem level. Saved changes stay in this browser and are not replaced by the defaults. Gem Level covers engraved gems and uncut gems, using the level in names such as Uncut Skill Gem (Level 19). Ignored listings are left out of scans and snapshots. Update drops stored listings that match the current filters before it fetches listing ids, and it does not recheck those purged ids. During discovery those ignored ids still count as found, then they are dropped before the cache is written.
- poe.ninja asks clients to cache economy data and identify themselves. This app caches prices and sends a descriptive User-Agent. The automatic refresh waits for the saved pricing frequency, defaulting to 6 hours, and fetches categories one at a time.
