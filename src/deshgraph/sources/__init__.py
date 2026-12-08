"""One module per source. Each turns raw records into mentions and items; match.py decides who is who.

    openalex     co-authors              (API, cached)
    patentsview  co-inventors            (USPTO bulk files, streamed in chunks)
    formd        people on one filing    (SEC quarterly ZIPs, addresses never read)
    linkedin     direct connections      (a volunteer's own export; emails and URLs dropped)
"""
