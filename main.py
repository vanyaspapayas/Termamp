from pathlib import Path
from mutagen import File
from rich.console import Console
from rich.table import Table
from rich import box
from rich.progress import track 
from rich.padding import Padding
from collections import defaultdict
from components.img2ascii import img_to_ascii
from components.storage import LocalStorage, SMBStorage
from components.player import mpvPlayer
from dotenv import load_dotenv

import argparse
import sqlite3
import subprocess
import os

BASE = Path(__file__).parent
MUSIC = BASE / "music"

load_dotenv(BASE / ".env")

# Errors

class AlbumNotFound(Exception):
    pass
class TrackNotFound(Exception):
    pass

def first(audio, tag):
    """ fix the stupid bug of mutagen """
    value = audio.get(tag)
    return value[0] if value else None

# DB interaction

def init_db(conn):
    """ Initialise database """
    conn.execute("""
        CREATE TABLE IF NOT EXISTS albums (
            id         INTEGER PRIMARY KEY,
            name       TEXT NOT NULL,
            author     TEXT NOT NULL,
            genre      TEXT,
            year       INTEGER,
            cover      TEXT,
            album_key  TEXT NOT NULL UNIQUE
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS tracks (
            id             INTEGER PRIMARY KEY,
            name           TEXT NOT NULL,
            author         TEXT NOT NULL,
            track_order    INTEGER,
            length         INTEGER,
            path           TEXT NOT NULL UNIQUE, 
            album_id       INTEGER REFERENCES albums(id),
            size           INTEGER,
            mtime          REAL
        )
    """)
    # genre might be an array tho TODO


def find_album_cover(album_dir, images):
    path_cover = None
    for image in images:
        if image.stem.lower() in {"cover", "picture", "front"} and image.is_relative_to(album_dir):
            path_cover = image
            break
    else:
        for image in images:
            if image.is_relative_to(album_dir):
                path_cover = image
                break
    return str(path_cover) if path_cover != None else None


def get_or_create_album(audio, path, conn, images):
    """ create albums if non existent. define album_key from album name and artist. return id """
    album_name = first(audio, 'album') or path.parent.name
    album_author = first(audio, 'albumartist') or first(audio, 'artist') or "Unknown Artist"
    album_key = album_name + album_author 
    album_key = album_key.strip() 
    album_key = album_key.lower()
    album_key = album_key.replace(' ', '_')

    cur = conn.execute("SELECT id FROM albums WHERE album_key = ?", (album_key,))
    res = cur.fetchone()


    if res is None: 
        name = album_name
        author = album_author
        genre = first(audio, 'genre')
        year = first(audio, 'date')

        # dir = BASE / root / path.parent
        path_cover = find_album_cover(path.parent, images)
                        
        
        cur = conn.execute("INSERT INTO albums (name, author, genre, year, album_key, cover) VALUES (?,?,?,?,?,?)", (name, author, genre, year, album_key, path_cover))
        return cur.lastrowid
    else:
        return res[0]

SIDES = "ABCDEFGH"

def track_label(n):
    if n is None:
        return "?"
    if n >= 100:
        return f"{SIDES[n // 100 - 1]}{n % 100}"
    return str(n)

def parse_track_number(raw):
    if not raw:
        return None
    head = str(raw).strip().split('/')[0].strip()
    if not head:
        return None
    if head.isdigit():
        return int(head)
    if head[0].upper() in SIDES and head[1:].isdigit():
        side = SIDES.index(head[0].upper()) + 1
        return side * 100 + int(head[1:])
    if head.upper() in SIDES:          # bare 'A' — one piece per side
        return (SIDES.index(head.upper()) + 1) * 100 + 1
    return None

def track_to_db(audio, rel, conn, images, size, mtime):
    """ add track to database according to schema """
    name = first(audio, 'title')
    author = first(audio, 'artist')
    length = int(audio.info.length)
    raw = first(audio, 'tracknumber')

    number = parse_track_number(raw)

    album_id = get_or_create_album(audio, rel, conn, images)

    conn.execute("INSERT INTO tracks (name, author, track_order, length, path, album_id, size, mtime) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(path) DO UPDATE SET name = excluded.name, author = excluded.author, length = excluded.length, album_id = excluded.album_id, size = excluded.size, mtime = excluded.mtime", (name,author,number,length, str(rel), album_id, size, mtime ))


def scan_path(storage, conn): 
    """ iterate all files in given path, add audio files to db """
    entries = storage.list_files()
    images = [Path(e.rel_path) for e in entries if Path(e.rel_path).suffix.lower() in {".png", ".jpg", ".jpeg"}]
    output = []
    known = {
        path: (size, mtime)
        for path, size, mtime in conn.execute("SELECT path, size, mtime FROM tracks")
    }

    for entry in track(entries, description="Scanning..."):
        rel = Path(entry.rel_path)

        if rel.suffix.lower() not in {".mp3", ".flac", ".m4a"}: continue
        if rel.name == "pineapple.mp3": continue

        prev = known.get(entry.rel_path)
        if prev is not None and prev[0] == entry.size and int(prev[1]) == int(entry.mtime):
            continue

        audio = None
        with storage.open_file(entry.rel_path) as f:
            try:
                audio = File(f, easy=True)
            except:
                print("File is not readable")
        
        if audio is None: continue # metadata is not readable, skip for now

        track_to_db(audio, rel, conn, images, entry.size, entry.mtime)
        output.append(rel)

    conn.commit()
    return output

# Getters

def list_albums(conn):
    albums = conn.execute("SELECT id, name, author, genre, year, cover FROM albums ORDER BY id;")
    datas = albums.fetchall()
    return [{"id": data[0], "name": data[1], "author": data[2], "genre": data[3], "year": data[4], "cover": data[5]} for data in datas]

def get_album(conn, id):
    album = conn.execute("SELECT name, author, genre, year, cover FROM albums WHERE id = ?;", (id, ))
    data = album.fetchone()
    if data is None: raise AlbumNotFound
    return {"name": data[0], "author": data[1], "genre": data[2], "year": data[3], "cover": data[4]}

def get_album_tracks(conn, id):
    tracks = conn.execute("SELECT name, author, track_order, length, path, album_id FROM tracks WHERE album_id = ? ORDER BY track_order", (id, ))

    datas = tracks.fetchall()
    return [{"name": data[0], "author": data[1], "track_order": data[2], "length": data[3], "path": data[4], "album_id": data[5]} for data in datas]

def get_track(conn, id): # in case i would like to make playlist. so far it shall be album centered
    track = conn.execute("SELECT name, author, track_order, length, path, album_id FROM tracks WHERE id = ?", (id, ))
    data = track.fetchone()
    if data is None: raise TrackNotFound
    return {"name": data[0], "author": data[1], "track_order": data[2], "length": data[3], "path": data[4], "album_id": data[5]}

def time_convert(seconds):
    minutes = seconds // 60
    seconds -= minutes * 60
    return f"{minutes}:{seconds:02d}"

def help(console):
    console.print("Commands:")
    table = Table(box = box.MINIMAL)
    table.add_column("Command", justify="left")
    table.add_column("Meaning", justify="left")
    table.add_row("albums", "List all albums")
    table.add_row("open <id>", "Open specific album by id")
    table.add_row("play", "Play the current album from start")
    table.add_row("play <id>", "Play the current album starting from specific track")
    table.add_row("back", "Leave the current album")
    table.add_row("scan", "Rescan the whole library")
    table.add_row("help", "You'll never guess what this does")
    table.add_row("secret", "dGhpcyB3aWxsIGdldCB5b3Ugcmlja3JvbGxlZC4=")
    table.add_row("exit", "Leave the application")
    console.print(table)

def scan(storage, console):
    init_db(conn)
    old_paths = [row[0] for row in conn.execute("SELECT path FROM tracks")]
    new = scan_path(storage,conn)
    differences = [str(x) for x in new if str(x) not in old_paths]
    console.print("Successfuly finished scanning.")
    if len(differences) == 1: console.print("New track added:")
    if len(differences) >= 2: console.print("New tracks added:")
    for difference in differences:
        console.print(difference)
    if len(differences) == 0: console.print("Nothing new.")
    conn.commit()

def rickroll(console):
    print(open(BASE / "components/secret.txt").read())
    try:
        subprocess.run(["afplay", BASE / "music" / "pineapple.mp3"])
        console.print("Hope you enjoyed it!")
    except:
        console.print("\nYou didn't like it? Oke :(")

def albums(console, layout):
    count = conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0]

    table = Table(box=box.SIMPLE)
    console.print()
    console.print(f"Total tracks in all albums: {count}")
    table.add_column("ID", justify="right", style="dim")
    table.add_column("Artist")
    table.add_column("Album")
    table.add_column("Year", justify="right", style="dim")

    for item in layout.items():
        album = item[1]
        table.add_row(str(item[0]), album["author"], album["name"], str(album["year"]))
    console.print(table)

def open_album(args,console, layout, storage):
    if len(args) <= 1: 
        console.print("Not enough arguments!")
        console.print("Reference: open 1")
        return None, None
    id = int(args[1])
    real_id = layout[id]['id']
    album = get_album(conn,real_id)

    console.rule(f"[bold]{album['author']} - {album['name']}[/bold]")
    console.print(f"[dim]{album['genre']} · {album['year']}[/dim]\n")

    if album['cover']: 
        console.print(img_to_ascii(storage.get_path(album['cover'])))
     
    tracks = get_album_tracks(conn, real_id)

    for track in tracks:
        console.print(track_label(track['track_order']), track['name'], time_convert(track['length']))
    # if album["cover"]:
    #     table = Table()
    #     try:
    #         layout = Table.grid(padding=(0, 3))
    #         layout.add_column()
    #         layout.add_column()
    #         layout.add_row(img_to_ascii(music / album["cover"]), table)
    #         console.print(Padding(layout, (0, 0, 0, 0)))
    #     except Exception:
    #         console.print(table)
    # else:
    #     console.print(table)
    return real_id, tracks

def play(console, args, current_album, current_album_data, player):
    if current_album is None:
        console.print("You shall first view the album, then play.")
        console.print("Reference: play <id>, <id> - a track id inside the album")
        console.print("Or just simply: play")

    if current_album is not None:
        try:
            index = 0
            if len(args) == 2:
                for i, track in enumerate(current_album_data):
                    if int(track["track_order"]) == int(args[1]):
                        index = i
                        break
                else:
                    raise IndexError
                
            queue = [track["path"] for track in current_album_data]
            player.load_queue(queue, index)
            console.print(f"Playing {queue[index]}")
        except ValueError:
            console.print("Track must be a number.")
        except IndexError:
            console.print("No such track number.")

def stop(console, args, current_album, current_album_data, player):
    queue = player.get_queue()
    trackindex = player.get_index()

    if len(queue) > 0:
        track = queue[trackindex]
        player.stop()
        console.print(f"Stopped playing {track}.")
    else:
        console.print("Nothing to stop.")

def resume(console, args, current_album, current_album_data, player):
    queue = player.get_queue()
    trackindex = player.get_index()
    track = queue[trackindex]

    if len(queue) > 0:
        player.resume()
        console.print(f"Resumed {track}.")
    else:
        console.print("Nothing to resume.")

def pause(console, args, current_album, current_album_data, player):
    queue = player.get_queue()
    trackindex = player.get_index()
    track = queue[trackindex]

    if len(queue) > 0:
        player.pause()
        console.print(f"Paused {track}.")
    else:
        console.print("Nothing to pause.")

def seek(console, sec, current_album, current_album_data, player):
    if ":" in sec:
        minute,second = map(int, sec.split(':'))
        seconds = second + minute * 60
        player.seek_abs(seconds)
    else:
        try:
            seconds = int(sec)
            player.seek_rel(sec)
        except ValueError:
            console.print("Please entry valid seconds")


def vol(console, sec, current_album, current_album_data, player):
    if str(sec).startswith(("-", "+")):
        player.volume_rel(int(sec))
    else:
        player.volume_abs(sec.strip('%'))
        
def reset(console, conn):
    try:
        conn.execute("DROP TABLE IF EXISTS tracks")
        conn.execute("DROP TABLE IF EXISTS albums")
        init_db(conn)
        conn.commit()
        console.print("DB is succesfuly reset\nDo not forget to run scan again!")
    except:
        console.print("Could not remove the database file")

def init_scan(storage, conn):
    init_db(conn)
    initial_scan = scan_path(storage, conn)
    count = len(initial_scan)
    return initial_scan, count

def create_albums_dict(conn):
    albums = list_albums(conn)
    layout = defaultdict(dict)
    albums.sort(key = lambda x: (x['author'], x['name']))
    for id, album in enumerate(albums):
        layout[id] = album
    return layout

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "-s", "--storage",
        choices=["local", "smb"],
        default="local",
        help="Where to load music from (default: local)",
    )
    parser.add_argument(
        "--no-scan",
        action="store_true",
        help="Skip scanning on startup",
    )

    cli_args = parser.parse_args()
    
    console = Console()
    print(open(BASE / "components/banner.txt").read())
    console.print("Termamp v0.0.3\n", highlight=False)

    # initial_scan, count = init_scan()

    storage = None
    conn = None

    if cli_args.storage == "local":
        storage = LocalStorage(MUSIC)
        conn = sqlite3.connect(BASE / "db" / "local.db")
    else:
        storage = SMBStorage(
            server=os.environ.get("SMB_SERVER"),
            share=os.environ.get("SMB_SHARE"),
            username=os.environ["SMB_USER"],
            password=os.environ["SMB_PASS"],
            cache_dir=Path(__file__).parent / "cache")
        conn = sqlite3.connect(BASE / "db" / "smb.db")

    with storage, mpvPlayer(storage) as player:
        init_db(conn)
        if cli_args.no_scan == False:
            init_scan(storage, conn)
        # REPL
        layout = create_albums_dict(conn)
        current_album = None
        current_album_data = None
        
        while True:
            line = input("$ ")
            line = line.strip()
            args = line.split()
            args[0] = args[0].lower()
            if args[0] == "help":
                help(console)
            elif args[0] == "scan":
                scan(storage, console)
                layout = create_albums_dict(conn)
            elif args[0] == "secret":
                rickroll(console)
            elif (args[0] == "back" and current_album is not None):
                stop(console, args, current_album, current_album_data, player)
                current_album = None
                current_album_data = None
                albums(console, layout)
            elif args[0] == "albums" or args[0] == "album" or args[0] == "list":
                current_album = None
                current_album_data = None
                albums(console, layout)
            elif args[0] == "open":
                current_album, current_album_data = open_album(args, console, layout, storage)
            elif args[0] == "play":
                play(console, args, current_album, current_album_data, player)
            elif args[0] == "stop":
                stop(console, args, current_album, current_album_data, player)
            elif args[0] == "pause":
                pause(console, args, current_album, current_album_data, player)
            elif args[0] == "resume" or args[0] == "continue":
                resume(console, args, current_album, current_album_data, player)
            elif args[0] == "back":
                console.print("Can be done only in album view mode.")
            elif args[0] == "go" or args[0] == "seek":
                if len(args) == 1:
                    console.print("Specify the offset in seconds or specific timestamp to go to.")
                else:
                    sec = args[1].strip()
                    seek(console, sec, current_album, current_album_data, player)
            elif args[0] == "vol":
                if len(args) == 1:
                    console.print("Specify volume in numbers")
                else:
                    sec = args[1].strip()
                    vol(console, sec, current_album, current_album_data, player)
            elif args[0] == "reset":
                reset(console, conn)
                layout = create_albums_dict(conn)
            elif args[0] == "quit" or args[0] == "exit":
                console.print("Bye!")
                console.print("Always remember to listen to good music.")
                break
            else:
                console.print("There is no such command. Check help")
                