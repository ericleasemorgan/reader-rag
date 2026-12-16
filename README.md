# Reader RAG

[The following is a "generated" description of reader-rag. Good enough for now. See the blog posting as well, [https://distantreader.org/blog/reader-rag/](https://distantreader.org/blog/reader-rag/)  --ELM]

Reader RAG is a suite of tools used to index and search Distant Reader study carrels at the sentence level. As such, it is an implementation of a technique called retrieval-augmented generation (RAG). Ironically, a large-language model is not required in order to use these tools, but it is highly desirable for semantic search and generation features.

The system parses text documents into structured sentences, indexes them using both SQLite FTS5 (full-text) and `sqlite-vec` (semantic vector embeddings), and provides a command-line interface to query the corpus and generate synthesized answers, summaries, or elaborations using a local LLM via Ollama.

## Features

- **Full-text Search:** Keyword-based search using SQLite FTS5.
- **Semantic Search:** Context-aware search using vector embeddings and cosine similarity, complete with query expansion, reranking, and context window expansion.
- **Hybrid Search:** Combines full-text and semantic search using Reciprocal Rank Fusion (RRF) for highly accurate retrieval.
- **Generative AI:** Summarize retrieved sentences or elaborate on specific prompts using a local LLM.
- **Persona & Length Controls:** Configure the LLM to respond as specific personas (e.g., "a helpful librarian") and dictate response length.
- **Citation Generation:** Extract bibliographic metadata from retrieved search results.
- **Document Reformatting:** Automatically group retrieved sentences into readable paragraphs based on embedding similarity.

## Prerequisites

* Python 3.9 or higher
* [Ollama](https://ollama.com/) installed and running locally (optional, but required for generation and semantic search features)
* SQLite with extension loading enabled (for `sqlite-vec`)
* You must have previously created or downloaded Distant Reader study carrels available in your local library before these scripts and tools will work.

## Installation

To install the tools, clone the repository from GitHub and use pip:

```bash
git clone https://github.com/ericleasemorgan/reader-rag.git
cd reader-rag
pip install -e .
```

## Data Preparation and Indexing

Before querying a study carrel, the raw text must be parsed, structured, and indexed. The `index.sh` script orchestrates this entire pipeline.

### 1. Initialize the Carrel
This step transforms plain text into XML, parses it into sentences using spaCy, generates HTML versions, and caches the sentences into CSV files.

```bash
./indexer/index.sh <carrel> initialize
```

### 2. Build the Full-Text Index
Creates an SQLite database and populates an FTS5 virtual table for fast keyword matching.

```bash
./indexer/index.sh <carrel> fulltext
```

### 3. Build the Semantic Index
Generates vector embeddings for every sentence using the configured Ollama embedding model and stores them in a `sqlite-vec` virtual table.

```bash
./indexer/index.sh <carrel> semantics
```

## Usage

Once installed and indexed, the tool can be invoked from the command line using the `rrag` command:

```bash
rrag --help
```

### Searching

Perform a full-text search:
```bash
rrag fulltext <carrel> --query "love"
```

Perform a semantic search (supports specialized types like `keywords`, `nouns`, `similarities`):
```bash
rrag semantics <carrel> --query "what is the nature of love?" --type simple
```

Perform a hybrid search (combines FTS5 and vector search):
```bash
rrag hybrid <carrel> --query "love and death"
```

### Generating and Reviewing Results

After performing a search, the results are cached locally. You can then process these results using the LLM.

Summarize the retrieved sentences:
```bash
rrag summarize
```

Elaborate on the retrieved sentences with a specific prompt:
```bash
rrag elaborate "Explain the historical context of these excerpts"
```

Review the raw retrieved sentences or as a CSV:
```bash
rrag review --format sentences
rrag review --format csv
```

Reformat the retrieved sentences into natural paragraphs:
```bash
rrag reformat
```

Get bibliographic citations for the documents that contributed to the search results:
```bash
rrag cite --format json
```

### Configuring Preferences

You can set the persona and desired response length for generative tasks (summarize, elaborate).

```bash
# Set the LLM persona
rrag set persona

# Set the response length
rrag set length
```

## Shell Wrappers and Workflows

The repository includes a collection of Bash scripts that act as convenience wrappers around the `rrag` CLI. These scripts simplify complex command sequences, enhance terminal readability (using standard Unix utilities like `fmt`, `less`, and `glow`), and leverage the system's internal caching to separate retrieval from generation.

### Workflow Automation
- **`./bin/describe <carrel>`**: Automatically extracts the top keywords from a carrel, searches for them, and uses the LLM to generate a comprehensive Markdown summary (`index.md`). It renders the result in the terminal using `glow`. Excellent for auto-generating documentation.
- **`./bin/about.sh <carrel>`**: Similar to `describe.sh`, but prints a quick, formatted summary of the carrel's main themes directly to standard output without saving to a file.

### Search and Reading
- **`./bin/search <type> <carrel> <query>`**: Executes a full-text, hybrid, or semantic search (silently caching the results), reformats the sentences into paragraphs, and opens them in `less` with the first query word highlighted.
- **`./bin/reformat`**: Takes previously cached search results and outputs them as well-formatted paragraphs via `less`.

### Configuration Wrappers
- **`./bin/persona`**: Clears the screen and launches the interactive prompt to set the LLM persona.
- **`./bin/length`**: Clears the screen and launches the interactive prompt to set the response length.

### Basic Generation Wrappers
- **`./bin/summarize`**: Clears the screen and summarizes the currently cached search results.
- **`./bin/elaborate <prompt>`**: Clears the screen and elaborates on the cached search results based on the provided prompt.

### Maintenance and Cataloging
- **`./bin/check`**: Iterates through all available study carrels, testing both full-text and semantic indices by querying their top keywords. Outputs a formatted table indicating which carrels are currently indexed.
- **`./bin/catalog`**: Fetches and formats a readable, paragraphized list of all locally available study carrels.

## Configuration

The system uses the following models by default (defined in `__init__.py`). Ensure these models are pulled in your local Ollama instance:
- **LLM:** `glm-5.2:cloud`
- **Embedder:** `locusai/multi-qa-minilm-l6-cos-v1`

## Architecture

The repository is divided into two main components:

1. **Indexing Pipeline (Bash & Python Scripts):**
   - `txt2xml.sh` / `txt2xml.py`: Converts plain text to TEI XML.
   - `morphadorn.sh` / `morphadorn.py`: Uses spaCy to mark up sentence boundaries.
   - `sentences2csv.py`: Extracts sentences to CSV files.
   - `xml2htm.sh`: Converts XML to HTML.
   - `fulltext-indexer.py`: Builds the SQLite FTS5 full-text index.
   - `vectorize.py`: Builds the SQLite-vec semantic embedding index.

2. **Query & RAG Engine (`rrag.py` & `__init__.py`):**
   - Provides the `click`-based CLI.
   - Handles query expansion, vector reranking, and deduplication.
   - Interfaces with Ollama for generation (`Summarizer`, `Elaborate`) and semantic search (`Semantics`, `Hybridizer`).

---
Eric Lease Morgan <eric_morgan@infomotions.com>  
December 16, 2026
