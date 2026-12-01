import os
from dotenv import load_dotenv
import asyncio
from supabase import acreate_client, AsyncClient
from supabase.client import AsyncClientOptions
import random

load_dotenv()

# initialize async Supabase client for listening to database changes
url: str = os.environ.get("SUPABASE_URL")
key: str = os.environ.get("SUPABASE_KEY")
async def create_async_supabase():
    supabase: AsyncClient = await acreate_client(
        url,
        key,
        options=AsyncClientOptions(
            schema="parking",
        )
    )
    return supabase

# runs when a record is updated in Supabase
# prints the payload sent by Supabase
def handle_record_updated(payload):
    print("record updated:", payload)

# listens for updates in the spaces table
async def subscribe_to_spaces(supabase: AsyncClient):
    channel = supabase.channel("room1")

    await (
         channel
        .on_postgres_changes("UPDATE", schema="parking", table="spaces", callback=handle_record_updated)
        .subscribe()
    )

async def upsert_site(supabase: AsyncClient, site_id: int | None, site_name: str):
    """
    Upserts a record into the sites tables on Supabase.
    :param supabase: Asynchronous Supabase client object.
    :param site_id: ID of the site. If None, a unique ID is automatically chosen on Supabase.
    :param site_name: Name of the site.
    :return: JSON object with data of uploaded record.
    """

    # site_id = 1: Cottage Grove
    # site_id = 2: Thomas and Mack
    if site_id is None:
        sites = await (
            supabase.table("sites")
            .upsert([{"site_name": site_name}])
            .execute()
        )
    else:
        sites = await (
            supabase.table("sites")
            .upsert([{"site_id": site_id, "site_name": site_name}])
            .execute()
        )
    return sites

async def upsert_lot(supabase: AsyncClient, lot_id: int | None, site_id: int, lot_name):
    """
    Upserts a record into the lots table on Supabase.
    :param supabase: Asynchronous Supabase client object.
    :param lot_id: ID of the lot. If None, a unique ID is automatically chosen on Supabase.
    :param site_id: ID of the site.
    :param lot_name: Name of the lot.
    :return: JSON object with data of uploaded record.
    """

    # lot_id = 1: Cottage Grove
    # lot_id = 2: Tropicana Garage

    # site_id = 1: Cottage Grove
    # site_id = 2: Thomas and Mack
    if lot_id is None:
        lots = await (
            supabase.table("lots")
            .upsert([{"site_id": site_id, "lot_name": lot_name}])
            .execute()
        )
    else:
        lots = await (
            supabase.table("lots")
            .upsert([{"lot_id": lot_id, "site_id": site_id, "lot_name": lot_name}])
            .execute()
        )

    return lots

async def upsert_floor(supabase: AsyncClient, floor_id: int | None, lot_id: int, floor_num):
    """
    Upserts a record into the floors table on Supabase.
    :param supabase: Asynchronous Supabase client object.
    :param floor_id: ID of the floor. If None, a unique ID is automatically chosen on Supabase.
    :param lot_id: ID of the lot.
    :param floor_num: Floor number on the given lot.
    :return: JSON object with data of uploaded record.
    """

    # lot_id = 1: Cottage Grove
    # lot_id = 2: Tropicana Garage
    if floor_id is None:
        floor = await (
            supabase.table("floors")
            .upsert([{"lot_id": lot_id, "floor_num": floor_num}])
            .execute()
        )
    else:
        floor = await (
            supabase.table("floors")
            .upsert([{"floor_id": floor_id, "lot_id": lot_id, "floor_num": floor_num}])
            .execute()
        )

    return floor

async def bulk_upsert_spaces(supabase: AsyncClient, spans: dict[int, dict[str, list[tuple[int, int]]]]):
    """
    Upserts spaces to Supabase in bulk for better performance. Used one lot at a time.
    :param supabase: Asynchronous Supabase client object.
    :param spans: A dictionary with floor_ids corresponding to a dictionary with the type of spot and ranges of spot_ids.
    :return: JSON object with data of uploaded records.
    """
    # written by claude.
    # ensures that none of the spot_ids from the spans are duplicates, since they need to be unique
    all_spans = []
    for floor_id, categories in spans.items():
        for category, pairs in categories.items():
            for start, end in pairs:
                all_spans.append((start, end, floor_id, category))
    all_spans.sort()
    for prev, curr in zip(all_spans, all_spans[1:]):
        if curr[0] <= prev[1]:
            raise ValueError(
                f"Spans overlap: {prev[3]} {prev[0]}-{prev[1]} (floor {prev[2]}) "
                f"and {curr[3]} {curr[0]}-{curr[1]} (floor {curr[2]})"
            )

    # the loop along with the probability calculations for occupancy was written by claude,
    # and the records.append block was written by me.
    # The loop claude generated initially worked but was difficult to understand, so I had it expand it out.
    # for each type of spot in every floor_id, expand every span into individual spot_ids
    # and based on the spot_id and floor_id, add the spot record to the records array
    records = []
    floor_ids = sorted(spans.keys())
    for floor_id, categories in spans.items():
        # calculates probabilities so that the lower floors are more occupied that the higher ones
        t = floor_ids.index(floor_id) / max(len(floor_ids) - 1, 1)  # 0 = lowest, 1 = highest
        p = 0.90 - 0.20 * t - 0.20 * t**2
        for category, pairs in categories.items():
            for start, end in pairs:
                for n in range(start, end + 1):
                    records.append({
                        "space_id": n,
                        "floor_id": floor_id,
                        "camera_id": 500,
                        "space_type": category,
                        "occupied": random.random() < p,
                    })

    # upsert all the records in one query rather than 1,000+
    return await supabase.table("spaces").upsert(records).execute()


async def add_seed_data(sb: AsyncClient):
    # upsert sites and lots
    print("Upserting Sites")
    await upsert_site(supabase=sb, site_id=1, site_name="Cottage Grove")
    await upsert_site(supabase=sb, site_id=2, site_name="Thomas and Mack")
    print("Upserting Lots")
    await upsert_lot(supabase=sb, lot_id=1, site_id=1, lot_name="Cottage Grove")
    await upsert_lot(supabase=sb, lot_id=2, site_id=2, lot_name="Tropicana Garage")
    print("Upserting Floors")
    # floor 1-6 of Cottage Grove (starts at floor_id 11 to sync with front end)
    await upsert_floor(supabase=sb, floor_id=11, lot_id=1, floor_num=1)
    await upsert_floor(supabase=sb, floor_id=12, lot_id=1, floor_num=2)
    await upsert_floor(supabase=sb, floor_id=13, lot_id=1, floor_num=3)
    await upsert_floor(supabase=sb, floor_id=14, lot_id=1, floor_num=4)
    await upsert_floor(supabase=sb, floor_id=15, lot_id=1, floor_num=5)
    await upsert_floor(supabase=sb, floor_id=16, lot_id=1, floor_num=6)
    # floor 1-4 of Tropicana Parking Garage
    await upsert_floor(supabase=sb, floor_id=17, lot_id=2, floor_num=1)
    await upsert_floor(supabase=sb, floor_id=18, lot_id=2, floor_num=2)
    await upsert_floor(supabase=sb, floor_id=19, lot_id=2, floor_num=3)
    await upsert_floor(supabase=sb, floor_id=20, lot_id=2, floor_num=4)
    print("Upserting Spaces")
    # space_id ranges for each floor in Cottage Grove,
    # calculated by having claude parse "webapp/data/garage-stalls-CG.json"
    cottage_grove_spans = { # holds the spans of spot_ids for the different types of spots for each floor_id
        11: {
            "Student": [(38, 46), (62, 74), (308, 311)],
            "Staff": [(1, 37), (47, 61), (104, 116), (135, 146),
                      (165, 220), (249, 293), (298, 307)],
            "Reserved": [(75, 103), (117, 134), (147, 164)],
            "Short Term Paid Parking": [(221, 248)],
            "Accessibility (ADA)": [(313, 316), (318, 330)],
            "Electric Vehicle": [(294, 297)],
            "Motorcycle": [(312, 312), (317, 317)],
        },
        12: {
            "Student": [(331, 622), (641, 658), (679, 699), (702, 720)],
            "Staff": [(623, 640), (659, 678)],
            "Accessibility (ADA)": [(700, 701), (721, 722)],
        },
        13: {
            "Student": [(723, 1091), (1094, 1112)],
            "Accessibility (ADA)": [(1092, 1093), (1113, 1114)],
        },
        14: {
            "Student": [(1115, 1483), (1486, 1504)],
            "Accessibility (ADA)": [(1484, 1485), (1505, 1506)],
        },
        15: {
            "Student": [(1507, 1875), (1878, 1896)],
            "Accessibility (ADA)": [(1876, 1877), (1897, 1898)],
        },
        16: {
            "Student": [(1899, 2235), (2238, 2256)],
            "Accessibility (ADA)": [(2236, 2237), (2257, 2258)],
        }
    }

    # space_id ranges for each floor in Tropicana Parking Garage,
    # calculated by having claude parse "webapp/data/garage-stalls-TR.json"
    tropicana_spans = {
        17: {
            "Student": [(2337, 2383), (2443, 2488), (2536, 2586), (2589, 2614),
                        (2642, 2664), (2688, 2733), (2736, 2755)],
            "Staff": [(2261, 2272), (2283, 2306), (2309, 2336), (2389, 2442),
                      (2493, 2521), (2529, 2535), (2617, 2641)],
            "Reserved": [(2273, 2274), (2384, 2388)],
            "Short Term Paid Parking": [(2665, 2687)],
            "Accessibility (ADA)": [(2259, 2260), (2275, 2282), (2307, 2308), (2587, 2588),
                                    (2615, 2616), (2734, 2735), (2756, 2757)],
            "Electric Vehicle": [(2489, 2492)],
            "Motorcycle": [(2522, 2528)],
        },
        18: {
            "Student": [(2760, 2775), (2780, 2812), (2817, 3238), (3241, 3293)],
            "Accessibility (ADA)": [(2758, 2759), (2776, 2779), (2813, 2816), (3239, 3240)],
        },
        19: {
            "Student": [(3296, 3311), (3320, 3780), (3783, 3834)],
            "Accessibility (ADA)": [(3294, 3295), (3312, 3319), (3781, 3782)],
        },
        20: {
            "Student": [(3837, 3852), (3855, 3886), (3891, 4029), (4032, 4281), (4286, 4392)],
            "Accessibility (ADA)": [(3835, 3836), (3853, 3854), (3887, 3890), (4030, 4031), (4282, 4285)],
        }
    }
    await bulk_upsert_spaces(supabase=sb, spans=cottage_grove_spans)
    await bulk_upsert_spaces(supabase=sb, spans=tropicana_spans)

    print("Finished adding seed data!!!")


# this function was created with the help of claude
# I asked it how to make subscribe_to_spaces() run in the background so that I could upsert data
# while also listening for updates in Supabase.
# I also asked claude for some help with the subscribe_to_spaces() function, but that was just to make sure
# I could safely remove the code I found redundant
async def main():
        sb_async = await create_async_supabase() # create asynchronous Supabase client
        await subscribe_to_spaces(sb_async)

        try:
            # add seed data for new schema with parking spaces
            await add_seed_data(sb_async)
            # loops infinitely to listen for Supabase record changes
            while True:
                await asyncio.sleep(1)
        finally:
            print("Closing supabase realtime connection...")
            await sb_async.remove_all_channels()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Closing program...")