# Reader RAG

Reader RAG is a suite of tools used to index and search Distant Reader study carrels at the sentence level. As such, it is an implementation of a technique called retrieval-augmented generation (RAG). Ironically, a large-language model is not required in order to use these tools, but it is desirable.


## Prerequisites

* Python 3.9 or higher
* [Ollama](https://ollama.com/) installed and running locally (optional, but required for generation and semantic search features)


## Installation

To install the tools, clone the repository from GitHub and use pip:

```bash
git clone https://github.com/ericleasemorgan/reader-rag.git
cd reader-rag
pip install -e .
```


## Usage

Once installed, the tool can be invoked from the command line using the `rrag` command:

```bash
rrag --help
```

---
Eric Lease Morgan <eric_morgan@infomotions.com>  
December 3, 2026
