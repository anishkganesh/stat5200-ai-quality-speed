# STAT 5200: AI Quality and Speed

This project asks whether access to ChatGPT helps professionals meet both a writing-quality benchmark and a time limit.

## Progress

The proposal, data preparation, R descriptive statistics, and completion-time replication are complete. The replicated Figure 1A effect, interval, and Supplementary Table S.1 time-regression estimate, standard error, and sample size match at the precision reported in the paper. The original quality-and-speed analysis is the next stage.

[Replication findings and matching details](results/replication_summary.md) · [Published-result comparison](results/tables/replication_comparison.csv) · [Independent verification](results/replication_verification.json)

![Replication of Figure 1A](results/figures/figure1a_replication.png)

## Paper and data

Noy, Shakked, and Whitney Zhang. 2023. "Experimental evidence on the productivity effects of generative artificial intelligence." *Science* 381(6654):187–192. [Paper](https://doi.org/10.1126/science.adh2586) · [Public data and code](https://osf.io/xd7qw/).

The dataset has one row per participant. Variable definitions, sample restrictions, and missingness are documented in the [codebook](data/codebook.md). The [source manifest](sources/manifest.json) records original download locations and checksums.

## Replication

The R analysis reproduces the completion-time result in Figure 1A and its unstandardized counterpart in Supplementary Table S.1, column 1. It compares changes in task time between randomized groups, with occupation-by-task-order and incentive controls and HC1 robust standard errors. The source's standardization and rounding rules are preserved.

The figure follows the authors' convention of using total group size when calculating mean error bars, even where time is missing. The [plotted-values table](results/tables/replication_means.csv) also records observed counts and intervals using those counts. The independent Python check reconstructs the time-analysis data from raw inputs and compares the R estimates and plotted values. Matching published precision does not imply identical software output or image pixels.

## Original project

The proposed outcome is a second-task average evaluator score of at least 5 out of 7, completed within 20 minutes. These are project benchmarks, not the study's official standards. The planned analysis compares success rates by randomized assignment using a linear probability model with robust standard errors, checking sensitivity to the targets and missing outcomes. This joint outcome has not yet been estimated.

The study concerns professional writing tasks in 2023; applying its results to other AI tools or workplace settings requires further evidence.

## Files

- `code/`: source retrieval, data preparation, R descriptives and replication, and independent verification.
- `data/raw/`: original downloads, stored locally and excluded from Git.
- `data/derived/participants.csv`: prepared analysis variables.
- `data/codebook.md`: variable and sample definitions.
- `results/`: generated tables, figure, findings, verification, and software versions.
- `sources/`: download manifest and locally stored original code.
- `proposal.tex`: the original one-page HW4 proposal.

## Reproduce

From the repository root, using Python 3.12 and R with Cairo graphics support:

```sh
python -m pip install -r requirements.txt
python code/fetch_sources.py
python code/build_data.py
Rscript code/descriptives.R
Rscript code/replicate_time.R
python code/verify_replication.py
```

Data preparation follows the authors' July 21, 2023 cleaning revision. The downloader verifies input checksums. The prepared file omits participant identifiers and written responses. The R scripts generate the statistics, figure, and replication summary directly from the data. No extra R packages are required. The recorded run used R 4.6.0 through WebR; native R uses the same scripts.

To compile the original proposal after running the descriptive script:

```sh
pdflatex proposal.tex
```
