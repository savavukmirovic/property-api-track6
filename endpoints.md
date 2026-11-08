GET /properties/{bbl} -> PropertyProfile {
  bbl:

    - Use 10 digits string. Convert at boundary using normalise_bbl
    - Tax-lot slot. 
    - It's the combination of Borough + Block + Lot.
    - Default format is 10 digits ID, e.g '1015590019' = borough 1 + block 01559 + lot 0019.
    - Sources don't always give that same format, we will need normalise_bbl()
    - PLUTO (Nyc Open data) - '1015590019.00000000', a decimal string, padded.
    - ACRIS, HPD - Separate fields, unpadded: borough 1, block 1559, lot 19
    - DOB, ECB	Separate fields, padded to 5: block 01559, lot 00019 (the lot gets 5   digits here, not 4)
  
  bin_list[]:
    - List of properties that can be on one BBl. Can be empty
    - Store Bin as 7-digit string.
    - Placeholder BINs: 1000000, 2000000, … 5000000 mean “no real building ID.”
        Test or junk records: block or lot 99999, or a BBL of all zeros.
        Condo lots: 7501+ is the billing lot for the whole building, and 1001–6999 are  individual units. Both are valid 10-digit BBLs, but they mean different things.
  
  address:
    - String, comes from PLUTO.
    - One lot can have many addresses. Corner buildings and large buildings often have several, for example one on the avenue and one on the cross street. The canary’s owner is “NEW IG 79TH LLC”, which hints that the building may also have an East 79th Street address. PLUTO gives you just one (its primary address), which is fine for a display label. If someone searches the other address, /search (via GeoSearch) still finds the right BBL, because GeoSearch knows all of a building’s addresses.
  
  borough:
    - Represent area of New York
    - We will have enum in the code (Manhattan, Bronx, Brooklyn, Queens, Staten Island)
    - BBL's first digit is Authoritative, and 1-5 is valid.
    - Every dataset writes it differently
        Format	Example	Where you’ll see it
        Digit	1–5	The first digit of BBL and BIN; ACRIS, DOB, ECB, HPD borough IDs
        Two-letter code	MN, BX, BK, QN, SI	PLUTO’s borough column
        Uppercase name	MANHATTAN, STATEN ISLAND	DOB, HPD and others, sometimes abbreviated (STATEN IS)
        County name	New York, Bronx, Kings, Queens, Richmond	Legal and recording contexts
    - Staten Island and ACRIS (important)

    - Important:   
        As far as I know, ACRIS doesn’t cover Staten Island. Its property records are kept by the Richmond County Clerk instead. Verify this against the data: query ACRIS Legals for borough 5 and see whether anything comes back.

        If it’s true, a Staten Island property will always return empty sales[], which is the same silent-empty trap again. Handle it explicitly:

        Note it in the handover document for Track 2.
        Don’t make “no sales” count as a positive signal in the risk score.
        Consider showing that sales history isn’t available for Staten Island, rather than an empty list that looks like “never sold.”

  zoning{district, overlay, far_built, far_max}:
    NYC’s zoning rules say, for every piece of land, what you’re allowed to build (homes, shops, offices, factories) and how big. For a buyer, this answers “what could this property become?”

    The four fields
    Field	Meaning	Canary	PLUTO column
    district	The base zoning district, which sets the allowed use and density	R10A	zonedist1
    overlay	An extra layer on top of a residential district, usually allowing ground-floor shops	C1-5	overlay1
    far_built	Floor Area Ratio actually built	8.92	builtfar
    far_max	The maximum FAR zoning allows	10	Derived; see below

  ownership{source: string, name: string, as_of: datestring},
  
  sales[]: "sales": [
  {
    "document_id": "2024041500123001",
    "doc_type": "DEED",
    "class_code_description": "DEEDS AND OTHER CONVEYANCES",
    "document_date": "2024-04-10",
    "amount": "18500000.00",
    "percent_trans": 100,
    "grantors": [{"name": "OLD OWNER LLC"}],
    "grantees": [{"name": "NEW IG 79TH LLC"}]
  }
]
  
  , permits[], violations{dob[], ecb[], hpd[]},
  risk{score, band, drivers[]},
  sources[{dataset, as_of}]
}



GET /search?q=<address> -> [{bbl, bin, label, confidence}]