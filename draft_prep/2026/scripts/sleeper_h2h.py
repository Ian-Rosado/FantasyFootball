#!/usr/bin/env python3
"""DyNasty (Sleeper) head-to-head + league-wide points-for over league history.

Walks the Sleeper dynasty **league chain** (each season links to the prior one via
`previous_league_id`), so one run spans every season from the franchise's first to the
current one. Managers are tracked by their **stable Sleeper user_id**, so team-name and
roster changes across seasons don't break the tallies (dynasty names change constantly).

Two things:
  1. HEAD-TO-HEAD — every meeting between two managers (regular season + playoffs),
     with the per-game score log and the overall record.
  2. TOTAL POINTS FOR — each manager's cumulative points across the span, ranked, with
     games + PPG (PPG is the fair column when an owner joined/left mid-span).

Managers are named by `--me` / `--vs` (and the PF table always covers the whole league).
An identifier matches a manager if it equals their Sleeper display_name OR is a
case-insensitive substring of any team name they've used in any season in range — so you
can name someone by their current team even if they've since renamed, or vice-versa.

Data: Sleeper public API (no auth, std-lib only).
  league/<id>                     -> season, previous_league_id, playoff_week_start
  league/<id>/users               -> user_id, display_name, metadata.team_name
  league/<id>/rosters             -> roster_id -> owner_id
  league/<id>/matchups/<week>     -> roster_id, matchup_id, points  (shared matchup_id = a game)

Usage:  python sleeper_h2h.py [--vs "name"] [--me IanPooHead] [--from 2023] [--to 2026] [--no-pf]
        --me / --vs   manager identifiers (display_name or team-name substring)
        --from / --to inclusive season-year range (default: entire chain)
        --league ID   current Sleeper league id (default DyNasty 1358499663992348672)
        --no-pf       skip the league-wide points-for table
Example: python sleeper_h2h.py --vs "Lisan al Caleb" --from 2023
"""
import urllib.request, urllib.error, json, time, argparse, sys

API = 'https://api.sleeper.app/v1'
DEFAULT_LEAGUE = '1358499663992348672'   # DyNasty (current season)
DEFAULT_ME = 'IanPooHead'                # Ian = "Team L.O.B"


def get(path, tries=4):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(API + path, headers={'User-Agent': 'gg-sleeper-h2h/1.0'})
            return json.load(urllib.request.urlopen(req, timeout=30))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            last = e
            time.sleep(1 + i)
        except urllib.error.URLError as e:
            last = e
            time.sleep(1 + i)
    raise SystemExit(f"Sleeper API unavailable ({last}) for {path}")


def build_chain(league_id):
    """Return [(year:int, league_id, playoff_week_start)] oldest->newest."""
    chain = []
    lid = league_id
    while lid:
        lg = get(f'/league/{lid}')
        if not lg:
            break
        chain.append((int(lg.get('season')), lid, lg.get('settings', {}).get('playoff_week_start', 15)))
        lid = lg.get('previous_league_id')
    chain.sort()
    return chain


def season_data(league_id):
    """users (uid->names), rid->oid for one season."""
    users = get(f'/league/{league_id}/users') or []
    rosters = get(f'/league/{league_id}/rosters') or []
    uname = {u['user_id']: (u.get('display_name'), (u.get('metadata') or {}).get('team_name'))
             for u in users}
    rid2oid = {r['roster_id']: r.get('owner_id') for r in rosters}
    return uname, rid2oid


def resolve(identifier, names_by_uid):
    """Map an identifier to a user_id via display_name (exact, case-insensitive) or
    a case-insensitive substring of any team name the manager has used."""
    ident = identifier.lower().strip()
    # exact display_name first
    for uid, names in names_by_uid.items():
        if any((dn or '').lower() == ident for dn, _ in names):
            return uid
    # substring of a team name
    hits = [uid for uid, names in names_by_uid.items()
            if any(ident in (tn or '').lower() for _, tn in names)
            or any(ident in (dn or '').lower() for dn, _ in names)]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise SystemExit(f"No manager matched '{identifier}'. Try a display name or a team-name fragment.")
    opts = ', '.join(sorted({f"{names_by_uid[h][-1][1] or names_by_uid[h][-1][0]}" for h in hits}))
    raise SystemExit(f"'{identifier}' is ambiguous — matched: {opts}. Be more specific.")


def main():
    ap = argparse.ArgumentParser(description='Sleeper head-to-head record + league points-for over history.')
    ap.add_argument('--me', default=DEFAULT_ME, help='your manager identifier (default IanPooHead)')
    ap.add_argument('--vs', help='opponent manager identifier (display name or team-name fragment)')
    ap.add_argument('--from', dest='from_year', type=int, help='first season year (default: earliest)')
    ap.add_argument('--to', dest='to_year', type=int, help='last season year (default: latest)')
    ap.add_argument('--league', default=DEFAULT_LEAGUE, help='current Sleeper league id')
    ap.add_argument('--no-pf', action='store_true', help='skip the league-wide points-for table')
    args = ap.parse_args()

    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

    chain = build_chain(args.league)
    if not chain:
        raise SystemExit('Could not read the league chain.')
    lo = args.from_year or chain[0][0]
    hi = args.to_year or chain[-1][0]
    span = [(yr, lid, pws) for (yr, lid, pws) in chain if lo <= yr <= hi]
    if not span:
        raise SystemExit(f'No seasons in range {lo}-{hi}. Chain covers {chain[0][0]}-{chain[-1][0]}.')

    # Collect per-season data; build a names-by-uid map across the span for resolution.
    seasons = []  # (yr, pws, uname, rid2oid)
    names_by_uid = {}
    latest_name = {}
    for (yr, lid, pws) in span:
        uname, rid2oid = season_data(lid)
        seasons.append((yr, pws, uname, rid2oid))
        for uid, nm in uname.items():
            names_by_uid.setdefault(uid, []).append(nm)
            latest_name[uid] = nm  # span is oldest->newest, so last wins

    me = resolve(args.me, names_by_uid)
    disp = lambda uid: (latest_name[uid][1] or latest_name[uid][0] or '?')

    # ---- Head-to-head ----
    if args.vs:
        opp = resolve(args.vs, names_by_uid)
        lid_by_year = {yr: lid for (yr, lid, _) in span}
        meetings = []  # (yr, wk, my_pts, opp_pts, playoff)
        for (yr, pws, uname, rid2oid) in seasons:
            my_rid = next((rid for rid, oid in rid2oid.items() if oid == me), None)
            op_rid = next((rid for rid, oid in rid2oid.items() if oid == opp), None)
            if my_rid is None or op_rid is None:
                continue
            for wk in range(1, 19):
                ms = get(f'/league/{lid_by_year[yr]}/matchups/{wk}')
                if not ms:
                    break
                bym = {}
                for m in ms:
                    bym.setdefault(m.get('matchup_id'), {})[m.get('roster_id')] = m.get('points')
                for mid, pts in bym.items():
                    if mid is not None and my_rid in pts and op_rid in pts:
                        mp, op = pts[my_rid], pts[op_rid]
                        if mp is not None and op is not None:
                            meetings.append((yr, wk, round(mp, 2), round(op, 2), wk >= pws))
        print(f'\n=== HEAD TO HEAD: {disp(me)} vs {disp(opp)}  ({lo}-{hi}) ===')
        w = l = t = mine = theirs = 0
        for (yr, wk, mp, op, po) in meetings:
            tag = 'PLAYOFF' if po else ''
            res = disp(me) if mp > op else (disp(opp) if op > mp else 'TIE')
            if mp > op: w += 1
            elif op > mp: l += 1
            else: t += 1
            mine += mp; theirs += op
            print(f'{yr} Wk{wk:<2} {tag:7}  {disp(me)[:16]:16} {mp:6}   {disp(opp)[:16]:16} {op:6}   -> {res}')
        rec = f'{w}-{l}' + (f'-{t}' if t else '')
        n = len(meetings)
        print(f'\n{disp(me)} record vs {disp(opp)}: {rec}  ({n} meeting{"s" if n!=1 else ""})')
        if n:
            print(f'  avg score in meetings: {disp(me)} {mine/n:.1f}  |  {disp(opp)} {theirs/n:.1f}')

    # ---- League-wide points for ----
    if not args.no_pf:
        pf = {}; games = {}
        lid_by_year = {yr: lid for (yr, lid, _) in span}
        for (yr, pws, uname, rid2oid) in seasons:
            for wk in range(1, 19):
                ms = get(f'/league/{lid_by_year[yr]}/matchups/{wk}')
                if not ms:
                    break
                for m in ms:
                    oid = rid2oid.get(m.get('roster_id'))
                    pts = m.get('points')
                    if oid is not None and pts is not None:
                        pf[oid] = pf.get(oid, 0) + pts
                        games[oid] = games.get(oid, 0) + 1
        print(f'\n=== TOTAL POINTS FOR  ({lo}-{hi}) ===')
        gmax = max(games.values()) if games else 0
        for i, (oid, p) in enumerate(sorted(pf.items(), key=lambda x: -x[1]), 1):
            g = games.get(oid, 0)
            partial = '*' if g < gmax else ' '
            star = ''
            if oid == me: star = '  <== you'
            elif args.vs and oid == opp: star = f'  <== {disp(oid)}'
            print(f'{i:2}. {disp(oid)[:26]:26} {p:9.2f}  {g:3}g  {p/g:6.2f} ppg {partial}{star}')
        if games and min(games.values()) < gmax:
            print(f'  * fewer than {gmax} games (owner joined/left mid-span) — compare by PPG')
        if pf:
            print(f'  league avg total PF: {sum(pf.values())/len(pf):.2f}')


if __name__ == '__main__':
    main()
