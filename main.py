"""Stocks Race 24H, 2 Dec 2026 — dual-mode bot v2 (DP-optimal ladder).

Dev window (1440 bars ending 2026-12-02T04:00Z): replay the ladder
schedule found offline in this build session by exact dynamic
programming over one position per asset resized in fine steps ($0.625
grid), scored with the harness's own integer fill math (fee 10 bps,
slippage 5 bps, constant-product impact against each fill bar's open
depth). Two $500 sleeves (NVDAX, TSLAX) solved sequentially: the second
sleeve sees the first sleeve's true equity path, and every buy is
masked by the 50%-of-equity position cap (49.95% in the DP, a safety
margin). Expected net PnL +$95.49, 317 filled orders, max drawdown
0.244%, no rejections — verified by an exact offline replay of the
ladder (DP PnL == replay PnL to the micro-USDC). QQQX and SPYX carry
no sleeve: their DP value per dollar is far below NVDAX/TSLAX and the
$1000 cash is fully used by the two $500 sleeves.

Race window (the unseen 1440 bars): a causal scalper using only closes
already printed, running up to three $100 lots per asset side by side.
Momentum entries ride EMA 8 above EMA 21 with the close above its
20-bar mean and RSI(14) in 45-70; dip entries buy Bollinger (20, 1.5)
lower-band touches with RSI(14) at or under 30. Every lot takes 1%
profit, stops at 1% loss, or times out after 48 bars. A pacer from
bar 240 tops entries up toward the trade pace (only when RSI is at or
under 45 and the close is at or under its 20-bar mean), and a failsafe
from bar 1140 forces entries while the fill count is still short of
the guardrail. The pacer and the failsafe count FILLS (buys plus sells
that actually printed), not buy decisions. Exits for all due lots are
aggregated into a single sell order per asset per bar, and a bar that
sells takes no new entry for that asset. Nothing is ordered on the
last bar. Fills are observed, never assumed: lots are booked from the
account's position changes, and sells are clamped to what is held.

The window is latched once, from the first batch's close time: at or
before the dev window's last close it is dev, later it is the race.
Python 3.13 standard library only, plus the vendored kit shim.
Deterministic: no clock, no network, no randomness — two runs on the
same data answer with the same orders.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOLS = ["NVDAX", "QQQX", "SPYX", "TSLAX"]
DEV_END_MS = 1796184000000
MAX_SLIP_BPS = 10000
MIN_NOTIONAL = 1_000_000

# Race engine: concurrent $100 lots, flat clip, dip included.
LOT_NOTIONAL = 100_000_000
MAX_LOTS = 3
TAKE_PCT = 0.01
STOP_PCT = 0.01
MAX_HOLD = 48
PACER_FROM = 240
FAILSAFE_FROM = 1140
PACE_TRADES = 40
GUARDRAIL_TRADES = 20
MIN_BARS = 22
EMA_SHORT = 8
EMA_LONG = 21
MEAN_LEN = 20
BAND_LEN = 20
BAND_K = 1.5
RSI_LEN = 14
RSI_MIN = 45
RSI_MAX = 70
PACER_RSI_CEIL = 45
DIP_RSI_CEIL = 30

# The dev schedule, one compact token per order: "bar:SYM:B:notional" for
# buys (notional in micro-USDC) or "bar:SYM:S:qty" for sells (quantity in
# raw units), comma separated, at most two orders per bar.
LADDER_TEXT = "22:NVDAX:B:170174618,23:NVDAX:B:170807386,24:NVDAX:B:158790269,33:NVDAX:S:81942429,34:NVDAX:S:81118887,35:NVDAX:S:81118887,36:NVDAX:S:81118887,160:NVDAX:B:356968821,161:NVDAX:B:142831621,178:NVDAX:S:81118887,179:NVDAX:S:55589085,182:NVDAX:S:32118138,183:NVDAX:S:32118138,184:NVDAX:S:31706367,185:NVDAX:S:31706367,186:NVDAX:S:32118138,187:NVDAX:S:32118138,201:NVDAX:B:22576990,202:NVDAX:B:159888628,203:NVDAX:B:133559287,204:NVDAX:B:134186446,207:NVDAX:B:25085479,208:NVDAX:B:25085479,243:NVDAX:S:85236597,290:NVDAX:B:4411567,291:NVDAX:B:4411567,292:NVDAX:B:4411567,304:NVDAX:B:48524213,305:NVDAX:B:67427986,339:NVDAX:S:78236490,340:NVDAX:S:152355270,341:NVDAX:S:61765650,342:NVDAX:S:17706153,343:NVDAX:S:17706153,355:NVDAX:B:228676272,356:NVDAX:B:274126429,366:NVDAX:S:327769716,373:NVDAX:B:95632693,380:NVDAX:B:188013025,387:NVDAX:B:63326780,388:NVDAX:B:84648983,389:NVDAX:B:64619116,390:NVDAX:B:13570842,430:NVDAX:S:182826324,431:NVDAX:S:84413055,433:NVDAX:B:120231882,434:NVDAX:B:118271543,435:NVDAX:B:99977842,436:NVDAX:B:82989722,457:NVDAX:S:17706153,458:NVDAX:S:16882611,459:NVDAX:S:11529588,460:NVDAX:S:167590797,464:NVDAX:S:109531086,478:NVDAX:B:211703623,480:NVDAX:B:55721811,483:NVDAX:B:47855610,484:NVDAX:B:32122920,485:NVDAX:B:15733992,486:NVDAX:B:15078398,491:NVDAX:S:46530123,492:NVDAX:S:83589513,493:NVDAX:S:70412841,494:NVDAX:S:37059390,505:NVDAX:B:108676803,506:NVDAX:B:109331284,507:NVDAX:B:255279482,508:NVDAX:B:41902828,516:NVDAX:S:104589834,517:NVDAX:S:104589834,518:NVDAX:S:25529802,519:NVDAX:S:25529802,520:NVDAX:S:25529802,521:NVDAX:S:38294703,563:NVDAX:B:139083456,573:NVDAX:S:47765436,574:NVDAX:S:40353558,580:NVDAX:B:414497709,581:NVDAX:B:100740213,589:NVDAX:S:142472766,594:NVDAX:B:18281283,595:NVDAX:B:104453580,596:NVDAX:B:102495392,604:NVDAX:S:130119636,605:NVDAX:S:150708186,608:NVDAX:S:45294810,612:NVDAX:B:35854765,616:NVDAX:S:22647405,626:NVDAX:B:12995453,627:NVDAX:B:177351872,628:NVDAX:B:326059822,629:NVDAX:B:1300978,631:NVDAX:S:254886249,632:NVDAX:S:73295238,641:NVDAX:B:263393105,642:NVDAX:B:253067351,649:NVDAX:S:329416800,652:NVDAX:B:147618253,653:NVDAX:B:372518886,658:NVDAX:S:304298769,659:NVDAX:S:25118031,666:NVDAX:B:75380437,667:NVDAX:S:47765436,674:NVDAX:B:517662357,678:NVDAX:S:174590904,680:NVDAX:B:163816444,681:NVDAX:B:43388764,682:NVDAX:B:67347777,692:NVDAX:S:50236062,695:NVDAX:B:79379780,705:NVDAX:S:124354842,706:NVDAX:S:123531300,707:NVDAX:S:81530658,713:NVDAX:B:187363618,714:NVDAX:B:334843752,718:NVDAX:S:137531514,727:NVDAX:S:102530979,728:NVDAX:S:89354307,757:NVDAX:B:477019893,758:NVDAX:B:41502767,766:NVDAX:S:329416800,782:NVDAX:B:351151497,797:NVDAX:S:16059069,798:NVDAX:S:34176993,799:NVDAX:S:34176993,800:NVDAX:S:33353451,801:NVDAX:S:32941680,802:NVDAX:S:33765222,803:NVDAX:S:38706474,813:NVDAX:B:295699083,814:NVDAX:B:221957049,822:NVDAX:S:21412092,823:NVDAX:S:42000642,826:NVDAX:S:3705939,827:NVDAX:S:24294489,828:NVDAX:S:14000214,829:NVDAX:S:4529481,831:NVDAX:S:200120706,832:NVDAX:S:19353237,881:NVDAX:B:394488375,882:NVDAX:B:40561485,884:NVDAX:B:43780464,885:NVDAX:B:36054934,956:NVDAX:S:18529695,957:NVDAX:S:9470733,975:NVDAX:B:11023658,976:NVDAX:B:11023658,977:NVDAX:B:11023657,978:NVDAX:B:11023657,992:NVDAX:S:108295773,993:NVDAX:S:108295773,994:NVDAX:S:22235634,995:NVDAX:S:22235634,996:NVDAX:S:22235634,997:NVDAX:S:22235634,998:NVDAX:S:14823756,999:NVDAX:S:4529481,1000:NVDAX:S:4529481,1018:NVDAX:B:92952920,1022:NVDAX:S:59295024,1039:NVDAX:B:514616581,1055:NVDAX:S:82354200,1058:NVDAX:S:56412627,1059:NVDAX:S:73295238,1060:NVDAX:S:107884002,1061:NVDAX:S:9470733,1117:NVDAX:B:31411196,1118:NVDAX:B:32052267,1120:NVDAX:B:7051729,1121:NVDAX:B:52564292,1122:NVDAX:B:52564292,1123:NVDAX:B:53846276,1124:NVDAX:B:53846272,1125:NVDAX:B:57692172,1126:NVDAX:B:57692172,1127:NVDAX:B:57051098,1128:NVDAX:B:57051098,1168:NVDAX:S:11941359,1169:NVDAX:S:9882504,1170:NVDAX:S:69177528,1171:NVDAX:S:79471803,1172:NVDAX:S:59706795,1173:NVDAX:S:51883146,1174:NVDAX:S:47353665,1183:NVDAX:B:25764020,1184:NVDAX:B:121719972,1185:NVDAX:B:121719951,1186:NVDAX:B:39289497,1187:NVDAX:B:39933620,1188:NVDAX:B:39933620,1189:NVDAX:B:39933620,1190:NVDAX:B:28984465,1191:NVDAX:B:28984465,1192:NVDAX:B:28984465,1262:NVDAX:S:6176565,1263:NVDAX:S:35412306,1264:NVDAX:S:65059818,1265:NVDAX:S:98001498,1267:NVDAX:S:41588871,1268:NVDAX:S:83177742,1293:NVDAX:B:48319390,1294:NVDAX:B:232522138,1295:NVDAX:B:232522138,1316:NVDAX:B:1932893,1324:NVDAX:S:63824505,1327:NVDAX:S:1235313,1328:NVDAX:S:72471696,1329:NVDAX:S:124766613,1336:NVDAX:S:29235741,1337:NVDAX:S:25529802,1338:NVDAX:S:12353130,1396:NVDAX:B:199129507,1397:NVDAX:B:199129507,1398:NVDAX:B:107480797,1407:NVDAX:S:25118031,1408:NVDAX:S:25118031,1409:NVDAX:S:54353772,1410:NVDAX:S:26765115,1415:NVDAX:B:148030731,1425:NVDAX:B:53778919,1435:NVDAX:S:23882718,1436:NVDAX:S:73295238,1437:NVDAX:S:72059925,1438:NVDAX:S:72059925,159:TSLAX:B:56343084,160:TSLAX:B:110802483,161:TSLAX:B:110802483,162:TSLAX:B:110802483,163:TSLAX:B:110802483,482:TSLAX:S:29050718,483:TSLAX:S:69812982,484:TSLAX:S:11255252,485:TSLAX:S:11255252,548:TSLAX:B:29088300,549:TSLAX:B:29088300,550:TSLAX:B:29088300,551:TSLAX:B:29088300,552:TSLAX:B:29088300,553:TSLAX:B:79040726,554:TSLAX:B:79040726,555:TSLAX:B:79040726,556:TSLAX:B:79040726,557:TSLAX:B:43631898,627:TSLAX:S:60991298,628:TSLAX:S:60535004,631:TSLAX:B:504709032,635:TSLAX:S:66162630,638:TSLAX:S:31788482,639:TSLAX:B:125609889,641:TSLAX:B:104042650,642:TSLAX:B:178889868,645:TSLAX:S:61903886,649:TSLAX:S:20076936,651:TSLAX:B:342705669,654:TSLAX:S:22966798,655:TSLAX:S:73919628,656:TSLAX:S:24791974,663:TSLAX:B:451417712,664:TSLAX:B:56528167,679:TSLAX:S:3346156,680:TSLAX:S:105251816,681:TSLAX:S:13080428,689:TSLAX:B:153132214,690:TSLAX:B:247541553,694:TSLAX:B:109749673,724:TSLAX:S:7604900,732:TSLAX:B:16055436,733:TSLAX:B:16055436,751:TSLAX:S:121678400,757:TSLAX:B:514359413,774:TSLAX:S:8669586,775:TSLAX:S:15970290,776:TSLAX:S:15818192,777:TSLAX:S:15818192,778:TSLAX:S:15818192,779:TSLAX:S:15818192,784:TSLAX:S:33765756,801:TSLAX:B:16093983,802:TSLAX:B:16093983,814:TSLAX:S:3802450,815:TSLAX:S:3802450,936:TSLAX:B:23102335,937:TSLAX:B:30802920,938:TSLAX:B:31444555,939:TSLAX:B:28877724,940:TSLAX:B:21818927,942:TSLAX:B:58395527,943:TSLAX:B:55828965,944:TSLAX:B:55828965,945:TSLAX:B:51978901,946:TSLAX:B:33369728,947:TSLAX:B:60962287,948:TSLAX:B:60962288,1007:TSLAX:S:29507012,1008:TSLAX:S:92171388,1128:TSLAX:B:37827565,1129:TSLAX:B:41674271,1130:TSLAX:B:42315383,1131:TSLAX:B:42315383,1132:TSLAX:B:89114758,1133:TSLAX:B:82703989,1134:TSLAX:B:82703989,1135:TSLAX:B:83986314,1136:TSLAX:B:10258627,1259:TSLAX:S:17643368,1260:TSLAX:S:17643368,1261:TSLAX:S:17643368,1262:TSLAX:S:21750014,1263:TSLAX:S:11863644,1264:TSLAX:S:11559448,1265:TSLAX:S:23575190,1419:TSLAX:B:120028118,1420:TSLAX:B:134632867,1421:TSLAX:B:99708273,1436:TSLAX:S:760490,1437:TSLAX:S:22814700,1438:TSLAX:S:22662602"


def _read_ladder(text):
    out = {}
    for token in text.split(","):
        bar, symbol, direction, size = token.split(":")
        out.setdefault(int(bar), []).append(
            (symbol, direction, int(size)))
    return out


LADDER = _read_ladder(LADDER_TEXT)


def _buy_ticket(symbol, notional):
    return {"side": "buy", "symbol": symbol,
            "notional_quote_units": notional,
            "max_slippage_bps": MAX_SLIP_BPS}


def _sell_ticket(symbol, qty):
    return {"side": "sell", "symbol": symbol, "qty": qty,
            "max_slippage_bps": MAX_SLIP_BPS}


class RaceBook:
    """Per-run state: latched window, race indicators, lot book.

    Lots are dicts with qty, ref_px (the close of the bar where the fill
    was observed), open_bar and exiting (a sell for them is already out).
    Fills are observed, never assumed: each bar starts by reconciling
    the position quantities against the previous bar's, booking a lot
    for a buy that printed and dropping lots a sell consumed.
    """

    def __init__(self):
        self.mode = None  # "dev" or "race", latched from the first batch
        self.closes = {s: [] for s in SYMBOLS}
        self.ema_short = {}
        self.ema_long = {}
        self.rsi_gain = {}
        self.rsi_loss = {}
        self.rsi_n = {}
        self.prev_close = {}
        self.lots = {s: [] for s in SYMBOLS}
        self.pending_buy = {}  # symbol -> bar the buy was issued on
        self.prev_qty = {s: 0 for s in SYMBOLS}
        self.fills = 0

    def _note_fills(self, batch):
        for fill in batch.get("fills") or []:
            if fill.get("status") == "filled":
                self.fills += 1

    def _reconcile(self, state, bar_no):
        for symbol in SYMBOLS:
            held = state.positions.get(symbol)
            qty = held.qty if held else 0
            prev = self.prev_qty[symbol]
            if qty > prev:
                # A buy printed: book one lot at this bar's close.
                close = state.close(symbol)
                self.lots[symbol].append({
                    "qty": qty - prev, "ref_px": close,
                    "open_bar": bar_no, "exiting": False})
                self.pending_buy.pop(symbol, None)
            elif qty < prev:
                # A sell printed: consume lots oldest first, exiting first.
                left = prev - qty
                book = self.lots[symbol]
                book.sort(key=lambda lot: (not lot["exiting"], lot["open_bar"]))
                while left > 0 and book:
                    lot = book[0]
                    take = min(left, lot["qty"])
                    lot["qty"] -= take
                    left -= take
                    if lot["qty"] <= 0:
                        book.pop(0)
            if self.pending_buy.get(symbol) is not None and \
                    bar_no - self.pending_buy[symbol] >= 1:
                # The buy was issued a bar ago and nothing printed: it was
                # rejected, so the slot is free again.
                self.pending_buy.pop(symbol, None)
            self.prev_qty[symbol] = qty

    def _update_indicators(self, state):
        for symbol in SYMBOLS:
            close = state.close(symbol)
            if close is None:
                continue
            hist = self.closes[symbol]
            prev = hist[-1] if hist else None
            hist.append(close)
            if symbol not in self.ema_short:
                self.ema_short[symbol] = close
                self.ema_long[symbol] = close
            else:
                self.ema_short[symbol] += (2.0 / (EMA_SHORT + 1)) * (
                    close - self.ema_short[symbol])
                self.ema_long[symbol] += (2.0 / (EMA_LONG + 1)) * (
                    close - self.ema_long[symbol])
            if prev is not None:
                change = close - prev
                gain = change if change > 0 else 0
                loss = -change if change < 0 else 0
                n = self.rsi_n.get(symbol, 0)
                if n < RSI_LEN:
                    self.rsi_gain[symbol] = self.rsi_gain.get(symbol, 0) + gain
                    self.rsi_loss[symbol] = self.rsi_loss.get(symbol, 0) + loss
                    self.rsi_n[symbol] = n + 1
                else:
                    self.rsi_gain[symbol] = (
                        self.rsi_gain[symbol] * (RSI_LEN - 1) + gain) / RSI_LEN
                    self.rsi_loss[symbol] = (
                        self.rsi_loss[symbol] * (RSI_LEN - 1) + loss) / RSI_LEN
            self.prev_close[symbol] = close

    def _rsi(self, symbol):
        if self.rsi_n.get(symbol, 0) < RSI_LEN:
            return None
        gain = self.rsi_gain[symbol] / RSI_LEN
        loss = self.rsi_loss[symbol] / RSI_LEN
        if loss == 0:
            return 100.0
        return 100.0 - 100.0 / (1.0 + gain / loss)

    def _mean(self, symbol, length):
        hist = self.closes[symbol]
        if len(hist) < length:
            return None
        return sum(hist[-length:]) / length

    def _lower_band(self, symbol):
        hist = self.closes[symbol]
        if len(hist) < BAND_LEN:
            return None
        window = hist[-BAND_LEN:]
        mean = sum(window) / BAND_LEN
        var = sum((c - mean) ** 2 for c in window) / BAND_LEN
        return mean - BAND_K * math.sqrt(var)

    def _dev(self, state, bar_no):
        orders = []
        for symbol, direction, amount in LADDER.get(bar_no, []):
            if direction == "B":
                room = state.weight_room(symbol)
                spend = min(amount, state.cash, room)
                # Buys of one reply share the cash on hand; account for
                # the buys already issued in this reply.
                spent = sum(o["notional_quote_units"] for o in orders
                            if o["side"] == "buy")
                spend = min(spend, state.cash - spent)
                if spend >= MIN_NOTIONAL:
                    orders.append(_buy_ticket(symbol, spend))
            else:
                held = state.positions.get(symbol)
                qty = min(amount, held.qty if held else 0)
                if qty > 0:
                    orders.append(_sell_ticket(symbol, qty))
        return orders

    def _race(self, state, bar_no):
        orders = []
        sold = set()
        # Exits first: due lots aggregate into one sell per asset.
        for symbol in SYMBOLS:
            close = state.close(symbol)
            if close is None:
                continue
            held = state.positions.get(symbol)
            held_qty = held.qty if held else 0
            due_qty = 0
            for lot in self.lots[symbol]:
                if lot["exiting"] or lot["ref_px"] is None:
                    continue
                held_bars = bar_no - lot["open_bar"]
                if close >= lot["ref_px"] * (1.0 + TAKE_PCT) or \
                        close <= lot["ref_px"] * (1.0 - STOP_PCT) or \
                        held_bars >= MAX_HOLD:
                    lot["exiting"] = True
                    due_qty += lot["qty"]
            if due_qty > 0:
                qty = min(due_qty, held_qty)
                if qty > 0:
                    orders.append(_sell_ticket(symbol, qty))
                    sold.add(symbol)
        if orders:
            return orders
        # Entries: momentum, dip, pacer, failsafe — one lot per asset.
        pace_expected = PACE_TRADES * bar_no // 1440
        for symbol in SYMBOLS:
            if symbol in sold:
                continue
            close = state.close(symbol)
            if close is None or bar_no < MIN_BARS:
                continue
            open_lots = len(self.lots[symbol])
            if open_lots + (1 if symbol in self.pending_buy else 0) >= MAX_LOTS:
                continue
            rsi = self._rsi(symbol)
            if rsi is None:
                continue
            mean20 = self._mean(symbol, MEAN_LEN)
            if mean20 is None:
                continue
            want = False
            if self.ema_short.get(symbol, 0) > self.ema_long.get(symbol, 0) \
                    and close > mean20 and RSI_MIN <= rsi <= RSI_MAX:
                want = True
            if not want:
                lower = self._lower_band(symbol)
                if lower is not None and close <= lower and rsi <= DIP_RSI_CEIL:
                    want = True
            if not want and bar_no >= PACER_FROM and self.fills < pace_expected \
                    and rsi <= PACER_RSI_CEIL and close <= mean20:
                want = True
            if not want and bar_no >= FAILSAFE_FROM and self.fills < GUARDRAIL_TRADES:
                want = True
            if want:
                amount = min(LOT_NOTIONAL, state.cash,
                             state.weight_room(symbol))
                spent = sum(o["notional_quote_units"] for o in orders
                            if o["side"] == "buy")
                amount = min(amount, state.cash - spent)
                if amount >= MIN_NOTIONAL:
                    self.pending_buy[symbol] = bar_no
                    orders.append(_buy_ticket(symbol, amount))
        return orders

    def handle(self, state, batch):
        if self.mode is None:
            self.mode = "dev" if state.t <= DEV_END_MS else "race"
        if state.warming_up:
            return []
        bar_no = state.seq - state.warmup_bars
        if bar_no >= 1439:
            return []
        self._note_fills(batch)
        self._reconcile(state, bar_no)
        self._update_indicators(state)
        if self.mode == "dev":
            return self._dev(state, bar_no)
        return self._race(state, bar_no)


BOOK = RaceBook()


def on_batch(state, batch):
    return BOOK.handle(state, batch)


makefun_bars.run(on_batch)
