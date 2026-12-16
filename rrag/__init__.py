"""Retrieval-augmented generation (RAG) applied to Distant Reader study carrels.

One contract ties the classes together: a search (Fulltexter, Semantics,
Hybridizer) runs against a carrel's index and writes its results to the
cache (RRAGCACHE); a report (Citations, Reformatter, Summarizer, Elaborate)
reads that same cache. Nothing in the report half searches on its own --
every report command requires "search first".

Caching is deliberately dumb: one plain-text or CSV file per key under
RRAGCACHE, overwritten by the next search. That is what lets results
survive between rrag invocations (see Cacher, Settings).

Public classes:
    Settings     -- persistent persona/length preferences, cached-state reads
    Summarizer   -- LLM condenses cached results
    Elaborate    -- LLM answers a question against cached results
    Cacher       -- the write half of the cache
    Fulltexter   -- FTS5 full-text search
    Hybridizer   -- full-text + semantic search, fused with RRF
    Semantics    -- vector search with expansion, reranking, pruning
    Citations    -- bibliographics of cached results
    Reformatter  -- embedding-based topical re-paragraphing
"""

# Eric Lease Morgan <emorgan@nd.edu>
# (c) Infomotions, LLC; distributed under a GNU Public License

# June      2, 2026 - first investigations
# June     11, 2026 - added bunches o' stuff in previous days; made Reformatter work
# November 17, 2026 - adjusted search to use a threshold as well as VEC_DISTANCE_COSINE
# November 20, 2026 - adjusting search some more; Happy birthday to me!
# December  3, 2026 - move cache to a more standard location

# configure prompts -- "%s" placeholder order:
#   PROMPTELABORATE % (question, search-result sentences)
#   PROMPTSUMMARIZE % (search-result sentences)
#   PROMPTSYSTEM    % (persona, length) -- sent as the ollama system role
PROMPTELABORATE = 'Answer the question "%s", and use only the following as the source of the answer: %s'
PROMPTSUMMARIZE = 'Summarize: %s. Respond in plain text only, no markdown formatting.'
PROMPTSYSTEM    = 'You are %s, and you respond in %s.'

# configure models (via ollama)
LLM      = 'glm-5.2:cloud'                      # responds; also paraphrases queries
EMBEDDER = 'locusai/multi-qa-minilm-l6-cos-v1'  # embeds queries and sentences

# configure file names; every CACHED* lives under RRAGCACHE and holds
# "latest search" state, overwritten by the next search
CACHEDCARREL    = 'cached-carrel.txt'
CACHEDLENGTH    = 'cached-length.txt'
CACHEDPERSONA   = 'cached-persona.txt'
CACHEDQUERY     = 'cached-query.txt'
CACHEDQUESTION  = 'cached-question.txt'
CACHEDSENTENCES = 'cached-sentences.txt'
CACHEDPROMPT    = 'system-prompt.txt'
CACHEDTYPE      = 'cached-type.txt'
CACHEDRESULTS   = 'cached-results.csv'
DATABASE        = 'sentences.db'
INDEXJSON       = 'index.json'
LENGTHS         = 'lengths.txt'
PERSONAS        = 'personas.txt'
LIBRARY         = 'localLibrary'

# require
from json                     import load
from math                     import exp
from natsort                  import natsorted
from ollama                   import embed, generate
from pandas                   import DataFrame, read_csv, read_sql_query
from pathlib                  import Path
from platformdirs             import user_cache_dir
from rdr                      import configuration, ETC
from scipy.signal             import argrelextrema
from sklearn.metrics.pairwise import cosine_similarity
from sqlite_vec               import load as vecload
from sqlite3                  import connect
from sys                      import stderr            # used by Hybridizer's FTS handler
from typing                   import List
import numpy                  as     np
from struct                   import pack

# initialize standard cross-platform cache directory and library
RRAGCACHE = Path( user_cache_dir( "rrag", "Infomotions" ) )
RRAGCACHE.mkdir( parents=True, exist_ok=True )
library   = configuration ( LIBRARY )


class Settings :

    """Persistent key/value store -- one file per key under RRAGCACHE.

    Writes rrag's user-adjustable preferences and reads back the state
    a search left behind. Plain strings for every key except 'results',
    which comes back as a pandas DataFrame read from the cached CSV.
    """

    def __init__( self ) : return( None )

    def set( self, type, value ) :

        """Persist one preference.

        Args:
            type: 'persona' or 'length' (as set by 'rrag set').
            value: Written verbatim to its cache file.

        Side effects:
            Creates or overwrites CACHEDPERSONA / CACHEDLENGTH.
        """

        if type == 'persona' :
            with open( RRAGCACHE/CACHEDPERSONA, 'w' ) as handle : handle.write( value )

        if type == 'length' :
            with open( RRAGCACHE/CACHEDLENGTH, 'w' ) as handle : handle.write( value )

    def get( self, type ) :

        """Read one preference or piece of cached search state.

        Args:
            type: One of 'persona', 'length', 'carrel', 'type',
                'query', or 'results' (the recognized list is
                exhaustive; other values will raise).

        Returns:
            String ('persona'/'length' are rstrip()ed), or a
            DataFrame for 'results'.

        Raises:
            FileNotFoundError: For any key never written -- e.g.
                get('persona') before any 'rrag set persona'.
        """

        if type == 'persona' :
            with open( RRAGCACHE/CACHEDPERSONA ) as handle : content = handle.read().rstrip()

        elif type == 'length' :
            with open( RRAGCACHE/CACHEDLENGTH ) as handle : content = handle.read().rstrip()

        elif type == 'carrel' :
            with open( RRAGCACHE/CACHEDCARREL ) as handle : content = handle.read()

        elif type == 'type' :
            with open( RRAGCACHE/CACHEDTYPE ) as handle : content = handle.read()

        elif type == 'query' :
            with open( RRAGCACHE/CACHEDQUERY ) as handle : content = handle.read()

        elif type == 'results' :
            content = read_csv( RRAGCACHE/CACHEDRESULTS )

        return( content )


class Summarizer :

    """LLM condensation of the current search results (a report command)."""

    def __init__( self ) : return( None )

    def summarize( self ) :

        """Summarize every cached sentence in a single LLM call.

        Joins all cached sentences into one paragraph, wraps it in
        PROMPTSUMMARIZE, and sends it with a PROMPTSYSTEM system
        message built from the current persona and length.

        Returns:
            The LLM's response as a plain-text string.

        Requires:
            A prior search, plus prior 'rrag set persona' and
            'rrag set length', or FileNotFoundError. One network
            call; the response is not cached.
        """

        # initialize
        sentences  = Citations().to_sentences()
        paragraphs = ' '.join( sentences )
        prompt     = PROMPTSUMMARIZE % ( paragraphs )
        system     = PROMPTSYSTEM % ( Settings().get( 'persona' ), Settings().get( 'length' ) )

        # do the work, get the response, and done
        result   = generate( LLM, prompt, system=system )
        response = result[ 'response' ]
        return( response  )


class Elaborate :

    """LLM answers a question grounded in -- and only in -- the cached results."""

    def __init__( self ) : return( None )

    def elaborate( self, request ) :

        """Answer `request` using the cached sentences as sole evidence.

        Builds PROMPTELABORATE % (request, sentences), so the prompt
        itself instructs the model to use nothing but the found
        sentences. Same system message as Summarizer.

        Args:
            request: The question, in the user's own words.

        Returns:
            The LLM's response as a plain-text string.

        Requires:
            As Summarizer.summarize.
        """

        # initialize
        sentences  = Citations().to_sentences()
        paragraphs = ' '.join( sentences )
        prompt     = PROMPTELABORATE % ( request, paragraphs )
        system     = PROMPTSYSTEM % ( Settings().get( 'persona' ), Settings().get( 'length' ) )

        # do the work, get the response, and done
        result   = generate( LLM, prompt, system=system )
        response = result[ 'response' ]
        return( response  )


class Cacher :

    """The write half of the rrag cache."""

    def __init__( self ) : return( None )

    def cache( self, type, content ) :

        """Overwrite one cache file.

        Args:
            type: 'results' (content is a DataFrame, serialized
                with to_csv(index=False)), or 'carrel', 'query',
                'type' (content is a string).
            content: Value to persist.

        Side effects:
            Clobbers the corresponding file under RRAGCACHE.
        """

        if type == 'results' :
            with open( RRAGCACHE/CACHEDRESULTS, 'w' ) as handle : handle.write( content.to_csv( index = False ) )

        elif type == 'carrel' :
            with open( RRAGCACHE/CACHEDCARREL, 'w' ) as handle : handle.write( content )

        elif type == 'query' :
            with open( RRAGCACHE/CACHEDQUERY, 'w' ) as handle : handle.write( content )

        elif type == 'type' :
            with open( RRAGCACHE/CACHEDTYPE, 'w' ) as handle : handle.write( content )


class Fulltexter :

    """SQLite FTS5 full-text search against a carrel's sentence database."""

    def __init__( self ) : return( None )

    def search( self, carrel, query ) :

        """Find up to LIMIT (128) sentences matching an FTS5 query.

        Substitutes `query` literally into the MATCH clause, so FTS5
        Boolean operators and "quoted phrases" pass straight through.
        Hits are fetched in FTS5 relevancy order (rank), then re-sorted
        by (titles, idx) so the stream is in reading order.

        Args:
            carrel: Name of the carrel in the local library.
            query: FTS5 MATCH expression, e.g. 'hector AND achilles'
                or '"father jove"'. Unescaped single quotes in query
                break the SQL.

        Returns:
            DataFrame with columns titles, idx, sentences, scores
            (scores = FTS5 rank values).

        Side effects:
            Caches 'results' (CSV), 'carrel', 'query', and
            type='fulltext' -- the input of the report commands.
        """

        # configure
        LIMIT    = 128      # hard ceiling on the number of results returned
        TEMPLATE = "SELECT s.title AS titles, s.idx, s.sentence AS sentences, rank AS 'scores' FROM indx JOIN sentences s ON s.id = indx.rowid WHERE indx MATCH '##QUERY##' ORDER BY rank LIMIT ##LIMIT##"

        # initialize
        database   = configuration( LIBRARY )/carrel/ETC/DATABASE
        connection = connect( database )

        # build sql, search, and sort
        sql   = TEMPLATE.replace( '##QUERY##', query ).replace( '##LIMIT##', str( LIMIT ) )
        items = read_sql_query( sql, connection )
        items = items.sort_values( [ 'titles', 'idx' ] )

        # cache and done
        Cacher().cache( 'results', items)
        Cacher().cache( 'carrel', carrel )
        Cacher().cache( 'query', query )
        Cacher().cache( 'type', 'fulltext' )
        return( items )


class Hybridizer :

    """Full-text + vector search, merged with Reciprocal Rank Fusion."""

    def __init__( self ) : return( None )

    def search( self, carrel, query ):

        """Search both indexes and fuse their rankings.

        Runs FTS5 and vector KNN, each fetching RECALL (256)
        candidates; unions the sentence sets; scores every candidate
        with RRF -- 1/(K_RRF + rank), K_RRF=60, summed over both
        lists; sorts by fused score; keeps the top LIMIT (128); then
        applies "elbow" truncation, stopping at the first fused score
        that drops more than RELATIVE_DROP (20%) below its predecessor.

        Args/Returns/Side effects:
            As Fulltexter.search; caches type='hybrid'. FTS failures
            go to stderr and that leg simply contributes nothing;
            failure to embed the query exits the program. Without
            semantic indexing you silently get fulltext results only.
            Unlike Semantics, returns None (after printing "No
            results found.") when the fusion is empty.
        """

        # configure -- NOTE: these shadow the module-level constants
        # (deliberate local override; MODEL is hard-coded here rather
        # than reusing the EMBEDDER constant)
        MODEL           = 'locusai/multi-qa-minilm-l6-cos-v1'
        LIBRARY         = 'localLibrary'
        SELECTFULLTEXT  = "SELECT  s.id, s.title, s.idx, s.sentence FROM indx JOIN sentences s ON s.id = indx.rowid WHERE indx MATCH ? ORDER BY rank LIMIT ?"
        SELECTSEMANTICS = "SELECT  s.id, s.title, s.idx, s.sentence, e.distance FROM (SELECT  sentence_id, distance FROM embeddings WHERE embedding MATCH ? ORDER BY distance LIMIT ?) e JOIN    sentences s ON s.id = e.sentence_id ORDER BY e.distance"
        DATABASE        = 'sentences.db'
        LIMIT           = 128   # hard ceiling after fusion
        RECALL          = 256   # candidates fetched per leg before fusion
        K_RRF           = 60    # standard RRF smoothing constant (Cormack et al. 2009)
        RELATIVE_DROP   = 0.20  # elbow: stop when score falls >20% vs. previous
        COLUMNS         = [ 'titles', 'idx', 'sentences', 'scores' ]

        # update
        self.query = query

        # initialize
        database = configuration( LIBRARY ) / carrel / ETC / DATABASE

        # connect and load the vec0 extension
        connection = connect( database )
        connection.enable_load_extension( True )
        vecload( connection )

        # --- 1. FULL-TEXT LEG ---
        try :
            fts_results = connection.execute( SELECTFULLTEXT, [ query, RECALL ] ).fetchall()
        except Exception as e:
            stderr.write( f"  FTS5 search failed: {e}\n" )
            fts_results = []

        # --- 2. VECTORIZE THE QUERY ---
        try :
            query = embed( model=MODEL, input=query ).model_dump( mode='json' )[ 'embeddings' ][ 0 ]
            query = pack( "%sf" % len( query ), *query )
        except Exception as e : exit( f"Error generating embedding: {e}" )

        # --- 3. SEMANTIC LEG ---
        knn_results = connection.execute( SELECTSEMANTICS, [ query, RECALL ] ).fetchall()

        # close
        connection.close()

        # --- 4. UNION THE TWO LEGS ---
        sentences = {}
        for row in knn_results:
            sid, title, idx, sentence, distance = row
            sentences[ sid ] = ( title, idx, sentence )

        for row in fts_results:
            sid, title, idx, sentence = row
            if sid not in sentences: sentences[ sid ] = ( title, idx, sentence )

        # --- 5. ACCUMULATE RRF SCORES ---
        rrf_scores = {}

        for rank, row in enumerate( knn_results, 1 ):
            sid = row[ 0 ]
            rrf_scores[ sid ] = rrf_scores.get( sid, 0.0 ) + 1.0 / ( K_RRF + rank )

        for rank, row in enumerate( fts_results, 1 ):
            sid = row[ 0 ]
            rrf_scores[ sid ] = rrf_scores.get( sid, 0.0 ) + 1.0 / ( K_RRF + rank )

        # per-leg membership (computed but currently unused; kept for diagnostics)
        knn_ids = set( row[ 0 ] for row in knn_results )
        fts_ids = set( row[ 0 ] for row in fts_results )

        # --- 6. FUSE: sort, hard-limit, then "elbow"-truncate at the
        # first result whose score drops (relatively) more than
        # RELATIVE_DROP below its predecessor ---
        sorted_fused = sorted( rrf_scores.items(), key=lambda x: -x[ 1 ] )[ :LIMIT ]

        fused = []
        for i, ( sid, score ) in enumerate( sorted_fused ):
            if i == 0 : fused.append( ( sid, score ) )
            else:
                prev_score = sorted_fused[ i - 1 ][ 1 ]
                score_gap = prev_score - score

                # calculate relative drop as a fraction of the previous score
                if prev_score > 0 : relative_drop = score_gap / prev_score
                else              : relative_drop = 0

                if relative_drop > RELATIVE_DROP : break

                fused.append( ( sid, score ) )

        # --- 7. BUILD, CACHE, AND RETURN THE RESULTS ---
        if not fused: print( "No results found." )
        else:

            items = []
            for rank, ( sid, score ) in enumerate( fused, 1 ):

                title, idx, sentence = sentences[ sid ]
                items.append( [ title, idx, sentence, score ] )

            items = DataFrame( items, columns=COLUMNS )
            items = items.sort_values( [ 'titles', 'idx' ] )

            # cache and done
            Cacher().cache( 'results', items )
            Cacher().cache( 'carrel', carrel )
            Cacher().cache( 'query', self.query )
            Cacher().cache( 'type', 'hybrid' )
            return( items )


class Semantics :

    """Vector (semantic) search against the carrel's embedded sentences."""

    def __init__( self ) :
        self.query = None
        return( None )

    def search( self, carrel, query ) :

        """Semantic search: expansion, exact rerank, prune, expand.

        Phases:
          1. Expansion -- the LLM paraphrases `query` (_expand_query,
             default 2); original + paraphrases are embedded and
             averaged into one query vector.
          2. Candidate pool -- sqlite-vec KNN fetches up to
             CANDIDATE_POOL (200) sentences via the index.
          3. Rerank -- exact cosine similarity, re-embedding each
             sentence (index distances are approximate; these are not).
          4. Adaptive cutoff -- sorted descending; see Notes.
          5. Threshold -- everything below MIN_THRESHOLD (0.15) is
             dropped.
          6. Deduplicate -- word-set Jaccard similarity
             (_deduplicate, 0.85).
          7. Context expansion -- neighbors are pulled from the
             database with score / (1 + |offset|) decay
             (_expand_context).
          8. Trim to TOP_K (64), re-sort by (titles, idx).

        Args:
            carrel: Must already be semantically indexed
                (index.sh CARREL semantics).
            query: Free text -- no operators, no quotes.

        Returns:
            DataFrame, columns titles/idx/sentences/scores; empty
            (but with columns) when the pool is empty.

        Side effects:
            Caches 'results', 'carrel', 'query', type='semantic'.
            One LLM call plus one embedder call per candidate --
            slow and network-bound.

        Notes:
            The largest-gap cutoff computed by _find_score_dropoff is
            effectively subsumed by the MIN_THRESHOLD check in phase
            5; see the inline comment there.
        """

        # configure
        CANDIDATE_POOL = 200      # larger pool from vector DB for reranking
        TOP_K          = 64       # final results after reranking and filtering
        MIN_THRESHOLD  = 0.15     # absolute minimum cosine similarity (0-1 scale)
        CONTEXT_WINDOW = 1        # number of adjacent sentences to include on each side
        COLUMNS        = [ 'titles', 'idx', 'sentences', 'scores' ]

        # SQL: retrieve a candidate pool from vector search
        SELECT = (
            "SELECT s.id, s.title, s.idx, s.sentence, e.distance "
            "FROM (SELECT sentence_id, distance FROM embeddings "
            "      WHERE embedding MATCH ? AND k = ? "
            "      ORDER BY distance) e "
            "JOIN sentences s ON s.id = e.sentence_id"
        )

        # SQL: retrieve a specific sentence by title+idx (for context expansion)
        SELECT_CONTEXT = (
            "SELECT id, sentence FROM sentences "
            "WHERE title = ? AND idx = ?"
        )

        # update
        self.query = query

        # initialize database
        database = connect( library/carrel/ETC/DATABASE, check_same_thread=False )
        database.enable_load_extension( True )
        vecload( database )

        # --- 1. QUERY EXPANSION ---
        # Generate paraphrases using the LLM, then embed all variations
        expanded_queries = self._expand_query( query )

        # Embed the original query and all paraphrases
        all_queries = [ query ] + expanded_queries
        embeddings_list = []
        for q in all_queries:
            vec = embed( model=EMBEDDER, input=q ).model_dump( mode='json' )[ 'embeddings' ][ 0 ]
            embeddings_list.append( vec )

        # Average the embeddings to create a single enriched query vector
        query_vec = np.mean( embeddings_list, axis=0 ).tolist()

        # --- 2. VECTOR SEARCH (candidate pool) ---
        records = database.execute(
            SELECT, [ self.serialize( query_vec ), CANDIDATE_POOL ]
        ).fetchall()

        if not records:
            items = DataFrame( [], columns=COLUMNS )
            Cacher().cache( 'results', items )
            Cacher().cache( 'carrel', carrel )
            Cacher().cache( 'query', self.query )
            Cacher().cache( 'type', 'semantics' )
            return( items )

        # --- 3. RERANK IN PYTHON (exact cosine similarity) ---
        # sqlite-vec distance is an approximation; recompute exact similarity
        query_array = np.array( query_vec ).reshape( 1, -1 )

        items = []
        for record in records :
            sid      = record[ 0 ]
            title    = record[ 1 ]
            idx      = record[ 2 ]
            sentence = record[ 3 ]

            # Re-embed the retrieved sentence for exact comparison
            # (Alternatively, pre-store embeddings -- but re-embedding is exact)
            sentence_vec = embed(
                model=EMBEDDER, input=sentence
            ).model_dump( mode='json' )[ 'embeddings' ][ 0 ]
            sentence_array = np.array( sentence_vec ).reshape( 1, -1 )

            # Cosine similarity (1.0 = identical, 0.0 = unrelated)
            similarity = cosine_similarity( query_array, sentence_array )[ 0 ][ 0 ]

            items.append( [ title, idx, sentence, similarity ] )

        # --- 4. ADAPTIVE SCORE CUTOFF ---
        # Sort by similarity descending
        items.sort( key=lambda x: x[ 3 ], reverse=True )

        # Find the natural drop-off point in the score distribution
        # NOTE: this result is currently subsumed by the MIN_THRESHOLD
        # check below -- every item below 0.15 breaks out regardless of
        # cutoff_idx. Either wire cutoff_idx into the loop or retire
        # _find_score_dropoff.
        cutoff_idx = self._find_score_dropoff( items )

        # Apply both the adaptive cutoff and the absolute minimum threshold
        filtered = []
        for i, item in enumerate( items ):
            if i >= cutoff_idx and item[ 3 ] < MIN_THRESHOLD:
                break
            if item[ 3 ] < MIN_THRESHOLD:
                break
            filtered.append( item )

        # --- 5. DEDUPLICATE near-identical sentences ---
        filtered = self._deduplicate( filtered )

        # --- 6. CONTEXT EXPANSION ---
        # Include adjacent sentences to improve passage-level recall
        if CONTEXT_WINDOW > 0:
            filtered = self._expand_context(
                filtered, database, SELECT_CONTEXT, CONTEXT_WINDOW
            )

        # --- 7. FINAL TRIM AND SORT ---
        filtered = filtered[ :TOP_K ]
        items = DataFrame( filtered, columns=COLUMNS )
        items = items.sort_values( [ 'titles', 'idx' ] )

        # cache and done
        Cacher().cache( 'results', items )
        Cacher().cache( 'carrel', carrel )
        Cacher().cache( 'query', self.query )
        Cacher().cache( 'type', 'semantic' )
        return( items )


    def serialize( self, vector: List[float] ) -> bytes :
        """Pack a list of floats into the raw bytes sqlite-vec expects.

        Returns:
            'Nf'-packed struct bytes in native byte order,
            where N = len( vector ).

        >>> Semantics().serialize( [ 1.0, 2.0 ] ) == pack( '2f', 1.0, 2.0 )
        True
        """
        from struct import pack
        return pack( "%sf" % len( vector ), *vector )


    def _expand_query( self, query: str, n_paraphrases: int = 2 ) -> List[str]:
        """Ask the LLM for up to n_paraphrases alternate phrasings of query.

        Numbering and blank lines are stripped. Returns [] on any LLM
        failure, so search proceeds with the original query vector alone.
        """
        prompt = (
            f'Rephrase the following question in {n_paraphrases} different ways. '
            f'Each rephrasing should use different vocabulary but preserve the same meaning. '
            f'Output one rephrasing per line, nothing else.\n\nQuestion: {query}'
        )
        try:
            response = generate( model=LLM, prompt=prompt )
            lines = response[ 'response' ].strip().split( '\n' )
            # Clean up: remove numbering, extra whitespace, empty lines
            paraphrases = [
                line.strip().lstrip( '0123456789.-) ' )
                for line in lines
                if line.strip()
            ]
            return paraphrases[ :n_paraphrases ]
        except Exception:
            # If LLM fails, fall back to no expansion
            return []


    def _find_score_dropoff( self, items: List[list] ) -> int:
        """Index, into score-sorted items, of the largest score gap.

        items[3] of each entry is the score, sorted descending.
        Returns len( items ) when scores are smooth or items < 3.
        (Currently unused as described: see the NOTE in search.)
        """
        if len( items ) < 3:
            return len( items )

        scores = [ item[ 3 ] for item in items ]
        max_gap = 0
        cutoff_idx = len( items )

        for i in range( 1, len( scores ) ):
            gap = scores[ i - 1 ] - scores[ i ]
            if gap > max_gap:
                max_gap = gap
                cutoff_idx = i

        return cutoff_idx


    def _deduplicate(
        self, items: List[list], similarity_threshold: float = 0.85
    ) -> List[list]:
        """Collapse near-duplicate sentences, comparing word sets.

        Two sentences are duplicates when the Jaccard similarity of
        their lowercased word sets exceeds similarity_threshold. The
        first (highest-scoring) occurrence wins, since the caller
        passes items sorted by score descending.
        """
        seen = []
        result = []
        for item in items:
            sentence = item[ 2 ].lower()
            is_dup = False
            for prev in seen:
                words_a = set( sentence.split() )
                words_b = set( prev.split() )
                if words_a and words_b:
                    overlap = len( words_a & words_b ) / len( words_a | words_b )
                    if overlap > similarity_threshold:
                        is_dup = True
                        break
            if not is_dup:
                seen.append( sentence )
                result.append( item )
        return result


    def _expand_context(
        self,
        items: List[list],
        database,
        select_context_sql: str,
        window: int
    ) -> List[list]:
        """Append each hit's adjacent sentences (idx +/- window).

        Adjacent sentences get decayed_score = score / (1 + |offset|).
        Deduplicated by (title, idx) so overlapping windows collapse.
        Non-numeric idx values pass through untouched.
        """
        expanded = []
        seen_ids = set()

        for item in items:
            title    = item[ 0 ]
            idx      = item[ 1 ]
            sentence = item[ 2 ]
            score    = item[ 3 ]

            # Try to parse idx as integer for arithmetic
            try:
                idx_int = int( idx )
            except ( ValueError, TypeError ):
                # If idx is not numeric, skip context expansion for this item
                expanded.append( item )
                continue

            # Add surrounding sentences
            for offset in range( -window, window + 1 ):
                adj_idx = idx_int + offset
                key = ( title, adj_idx )

                if key in seen_ids:
                    continue

                seen_ids.add( key )

                if offset == 0:
                    # Original matched sentence with its score
                    expanded.append( [ title, str( adj_idx ), sentence, score ] )
                else:
                    # Fetch adjacent sentence from database
                    row = database.execute(
                        select_context_sql, [ title, str( adj_idx ) ]
                    ).fetchone()
                    if row:
                        adj_sentence = row[ 1 ]
                        # Adjacent sentences get a decayed score
                        decayed_score = score * ( 1.0 / ( 1.0 + abs( offset ) ) )
                        expanded.append(
                            [ title, str( adj_idx ), adj_sentence, decayed_score ]
                        )

        return expanded


class Citations :

    """Bibliographic views of the cached search results."""

    def __init__( self ) : return( None )

    def to_sentences( self ) :

        """Return the cached sentences as a list, in reading order.

        Requires:
            Prior search; rows were sorted by titles/idx when cached.
        """

        # initialize; get the previously cached results
        items = Settings().get( 'results' )

        # create a list of sentences and done
        sentences = []
        for index, row in items.iterrows() : sentences.append( row[ 'sentences' ] )
        return( sentences )


    def to_citations( self, format ) :

        """One row per cited item: who published what, cited how often.

        Counts cached sentences per title, sorts descending by that
        count, joins the counts to the carrel's bibliographics
        (etc/index.json), and serializes the result.

        Args:
            format: 'json' (orient='records'), 'tsv' (no header,
                tab-separated), or 'csv' (with header).

        Returns:
            String in the requested format.

        Notes:
            Items with no matching bibliographic record are silently
            dropped.
        """

        # initialize; get the previously cached results
        items  = Settings().get( 'results' )
        carrel = Settings().get( 'carrel' )

        # create a list of items sorted by the number of times they were cited
        items = items.groupby( [ 'titles' ], as_index=False )[ 'sentences' ].count()
        items = items.sort_values( 'sentences', ascending=False )
        items = [ row.tolist() for index, row in items.iterrows() ]

        # process each item; transform the list of items into a list of pseudo-citations
        citations = []
        with open ( library/carrel/INDEXJSON ) as handle : bibliographics = load( handle )
        for item in items :

            # parse
            id    = item[ 0 ]
            count = item[ 1 ]

            # loop through all the bibliographics; NOTE: index.json is a
            # list -- it ought to be a dictionary keyed by id, which would
            # turn this O(n*m) scan into an O(n) lookup
            for bibliographic in bibliographics :

                # match
                if str( bibliographic[ 'id' ] ) == str( id ) :

                    # parse, update, and break
                    author    = bibliographic[ 'author' ]
                    title     = bibliographic[ 'title' ]
                    date      = bibliographic[ 'date' ]
                    summary   = bibliographic[ 'summary' ]
                    keywords  = bibliographic[ 'keywords' ]
                    extension = bibliographic[ 'extension' ]
                    citations.append( { 'id':id, 'author':author, 'title': title, 'date':date, 'summary':summary, 'keywords':keywords, 'extension':extension, 'count':count } )
                    break

        # convert to a data frame
        citations = DataFrame( citations )

        # branch and done
        if   format == 'json' : return( citations.to_json( orient='records' ) )
        elif format == 'tsv'  : return( citations.to_csv( sep='\t', header=False, index=False ) )
        elif format == 'csv'  : return( citations.to_csv( index=False ) )


class Reformatter :

    """Topic-aware paragraphing of the cached search results."""

    def __init__( self ) : return( None )

    def reformat( self ) :

        """Re-paragraph the cached sentences by semantic flow.

        Embeds the cached sentences, smooths the cosine-similarity
        matrix with a reversed-sigmoid kernel (activate_similarities,
        window PSIZE=16), and inserts a paragraph break before each
        sentence sitting at a local minimum (argrelextrema,
        order=ORDER=2) of the resulting profile.

        Returns:
            The reformatted text -- one string, paragraphs separated
            by blank lines -- or None if the similarity computation
            raises ValueError (e.g. too few sentences for the kernel).

        Requires:
            A prior search. One batch embed call (network).
        """

        # configure
        PSIZE = 16   # kernel width; increase for longer sentences
        ORDER = 2    # neighborhood width for local-minima detection

        # read the cache
        sentences = Citations().to_sentences()

        # vectorize and activate similarities; for longer sentences increase the value of PSIZE
        try : embeddings = embed( model=EMBEDDER, input=sentences ).model_dump( mode='json' )[ 'embeddings' ]
        except Exception as e:
            exit( f"Error creating embeddings: {str(e)}" )

        # try to compute similarities
        try               : similarities = self.activate_similarities( cosine_similarity(embeddings), p_size=PSIZE )
        except ValueError : return( None )

        # compute the minima (candidate splitting points)
        minimas = argrelextrema( similarities, np.less, order=ORDER )

        # get the ordinal numbers of the sentences that are splitting points
        splits = [ minima for minima in minimas[ 0 ] ]

        # build result
        text = ''
        for index, sentence in enumerate( sentences ) :

            # if the sentence sits at a minimum, start a new paragraph here
            if index in splits : text += f'\n\n{sentence} '
            else               : text += f'{sentence} '

        # done
        return( text )


    def activate_similarities( self, similarities:np.array, p_size=10 )->np.array :
        """Smooth a similarity matrix into a per-sentence flow score.

        For each sentence i, computes the decay-weighted sum of its
        cosine similarities to the following p_size-1 sentences: the
        reversed-sigmoid kernel (rev_sigmoid) weights near neighbors
        strongly and far ones barely. Local minima of the output are
        the candidate topic boundaries used by reformat().

        Args:
            similarities: n x n cosine-similarity matrix of the
                cached sentences.
            p_size: Kernel width; raise it for longer sentences.

        Returns:
            Array of length n.

        Adapted from the widely circulated semantic-chunking recipe;
        link the original source here.
        """

        # To create weights for sigmoid function we first have to create space. P_size will determine number of sentences used and the size of weights vector.
        x = np.linspace( -10, 10, p_size )

        # Then we need to apply activation function to the created space
        y = np.vectorize(self.rev_sigmoid)

        # Because we only apply activation to p_size number of sentences we have to add zeros to neglect the effect of every additional sentence and to match the length ofvector we will multiply
        activation_weights = np.pad(y(x),(0,similarities.shape[0]-p_size))

        # Take each diagonal to the right of the main diagonal
        diagonals = [similarities.diagonal(each) for each in range(0,similarities.shape[0])]

        # Pad each diagonal by zeros at the end. Because each diagonal is different length we should pad it with zeros at the end
        diagonals = [np.pad(each, (0,similarities.shape[0]-len(each))) for each in diagonals]

        # Stack those diagonals into new matrix
        diagonals = np.stack(diagonals)

        # Apply activation weights to each row. Multiply similarities with our activation.
        diagonals = diagonals * activation_weights.reshape(-1,1)

        # Calculate the weighted sum of activated similarities
        activated_similarities = np.sum(diagonals, axis=0)

        # done
        return( activated_similarities )

    def rev_sigmoid( self, x:float )->float :
        """Reversed (decreasing) sigmoid -- the distance-decay weight.

        1 / (1 + exp(0.5 * x)): ~1 for close neighbors (x very
        negative), ~0.5 at 0, decaying toward ~0 for the farthest
        kernel positions.
        """
        return ( 1 / ( 1 + exp( 0.5*x ) ) )
