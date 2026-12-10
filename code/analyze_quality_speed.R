# Original STAT 5200 analysis of the outcome proposed in HW4.
# Run from the repository root: Rscript code/analyze_quality_speed.R
# Uses base R only. Source data and exclusions are documented in data/codebook.md.
# The HW4 primary benchmark is fixed at grade >= 5 and time <= 20 minutes.
# The 3 x 3 sensitivity grid below was selected for this final analysis; it is
# exploratory, not preregistered, and is reported in full (no significance filter).
options(digits = 16)
dir.create('results/tables', recursive = TRUE, showWarnings = FALSE)
dir.create('final_report', recursive = TRUE, showWarnings = FALSE)
d <- read.csv('data/derived/participants.csv', stringsAsFactors = FALSE)
stopifnot(nrow(d) == 453L, all(d$treatment %in% 0:1),
          all(d$overall2[!is.na(d$overall2)] >= 1),
          all(d$overall2[!is.na(d$overall2)] <= 7),
          all(d$time2[!is.na(d$time2)] >= 0))
main <- d[d$incentive_arm %in% c('linear', 'convex'), ]
observed <- complete.cases(main[, c('time2', 'overall2')])
cc <- main[observed, ]
stopifnot(nrow(main) == 359L, nrow(cc) == 352L,
          sum(main$treatment == 0) == 187L,
          sum(cc$treatment == 0) == 186L)

# A binary linear probability model with an intercept and assignment indicator
# equals the difference in observed success rates. HC1 permits heteroskedasticity.
# The t reference with n - 2 df is a conventional approximation, not an exact
# finite-sample randomization distribution. Inference is for observed outcomes.
estimate <- function(z, grade_cutoff, time_cutoff, label) {
  z$success <- as.integer(z$overall2 >= grade_cutoff & z$time2 <= time_cutoff)
  fit <- lm(success ~ treatment, data = z)
  X <- model.matrix(fit)
  n <- nrow(X)
  k <- fit$rank
  stopifnot(k == 2L, !anyNA(z$success))
  bread <- solve(crossprod(X))
  meat <- crossprod(X * as.numeric(residuals(fit)))
  V <- (n/(n-k)) * bread %*% meat %*% bread
  b <- unname(coef(fit)['treatment'])
  se <- sqrt(V['treatment', 'treatment'])
  crit <- qt(0.975, n-k)
  rate <- vapply(0:1, function(g) mean(z$success[z$treatment == g]), numeric(1))
  stopifnot(abs(b - (rate[2] - rate[1])) < 1e-12)
  data.frame(model = label, grade_cutoff = grade_cutoff, time_cutoff = time_cutoff,
    n = n, n_control = sum(z$treatment == 0), n_treatment = sum(z$treatment == 1),
    successes_control = sum(z$success[z$treatment == 0]),
    successes_treatment = sum(z$success[z$treatment == 1]),
    rate_control = rate[1], rate_treatment = rate[2],
    intercept = unname(coef(fit)['(Intercept)']), effect = b,
    hc1_se = se, residual_df = n-k, ci95_lower = b-crit*se,
    ci95_upper = b+crit*se, p_value = 2*pt(-abs(b/se), df = n-k))
}
primary <- estimate(cc, 5, 20, 'Primary complete outcomes')
positive_time <- estimate(cc[cc$time2 > 0, ], 5, 20, 'Exclude reported zero minutes')
models <- rbind(primary, positive_time)
write.csv(models, 'results/tables/final_models.csv', row.names = FALSE)

# All rows of the planned local sensitivity grid use the same complete cohort.
grid <- expand.grid(grade_cutoff = c(4.5, 5, 5.5), time_cutoff = c(15, 20, 25))
grid <- grid[order(grid$grade_cutoff, grid$time_cutoff), ]
sensitivity <- do.call(rbind, lapply(seq_len(nrow(grid)), function(i)
  estimate(cc, grid$grade_cutoff[i], grid$time_cutoff[i], 'Threshold sensitivity')))
write.csv(sensitivity, 'results/tables/final_threshold_sensitivity.csv', row.names = FALSE)

# Outcome categories and marginal benchmarks use the SAME complete cohort.
# A missing grade or time is never silently replaced with a failure or zero.
groups <- do.call(rbind, lapply(0:1, function(g) {
  a <- main[main$treatment == g, ]
  z <- cc[cc$treatment == g, ]
  good <- z$overall2 >= 5
  fast <- z$time2 <= 20
  data.frame(treatment = g, group = if(g == 0) 'Control' else 'ChatGPT assignment',
    assigned_n = nrow(a), time_observed_n = sum(!is.na(a$time2)),
    grade_observed_n = sum(!is.na(a$overall2)), complete_n = nrow(z),
    missing_either_n = nrow(a)-nrow(z), quality_success_n = sum(good),
    time_success_n = sum(fast), joint_success_n = sum(good & fast),
    quality_only_n = sum(good & !fast), time_only_n = sum(!good & fast),
    neither_n = sum(!good & !fast), quality_rate = mean(good),
    time_rate = mean(fast), joint_rate = mean(good & fast))
}))
stopifnot(all(groups$joint_success_n + groups$quality_only_n +
              groups$time_only_n + groups$neither_n == groups$complete_n))
write.csv(groups, 'results/tables/final_group_summary.csv', row.names = FALSE)

# Conservative finite-sample bounds: allow every incomplete outcome to be 0/1,
# even if an observed component already implies failure. These are possible
# full-sample rate differences, not 95% confidence intervals or bias corrections.
N0 <- groups$assigned_n[1]; N1 <- groups$assigned_n[2]
S0 <- groups$joint_success_n[1]; S1 <- groups$joint_success_n[2]
M0 <- groups$missing_either_n[1]; M1 <- groups$missing_either_n[2]
lower <- S1/N1 - (S0+M0)/N0
upper <- (S1+M1)/N1 - S0/N0
bounds <- data.frame(approach = 'All incomplete outcomes unrestricted',
  n = nrow(main), n_control = N0, n_treatment = N1,
  missing_control = M0, missing_treatment = M1,
  lower_difference = lower, upper_difference = upper)

# Tighter logical bounds retain a known failure whenever an observed component
# fails its threshold. Missing values have not been imputed as failures.
known_fail <- (!is.na(main$overall2) & main$overall2 < 5) |
              (!is.na(main$time2) & main$time2 > 20)
known_success <- observed & main$overall2 >= 5 & main$time2 <= 20
known_success[is.na(known_success)] <- FALSE
unknown <- !known_fail & !known_success
U0 <- sum(unknown & main$treatment == 0)
U1 <- sum(unknown & main$treatment == 1)
bounds <- rbind(bounds, data.frame(approach = 'Use observed failing components',
  n = nrow(main), n_control = N0, n_treatment = N1,
  missing_control = U0, missing_treatment = U1,
  lower_difference = S1/N1 - (S0+U0)/N0,
  upper_difference = (S1+U1)/N1 - S0/N0))
write.csv(bounds, 'results/tables/final_missingness_bounds.csv', row.names = FALSE)

# All numerical prose and report tables are exported directly from calculations.
# Keep the report portable: only main.tex and this generated results.tex are needed.
fmt <- function(x, digits = 1) formatC(x, format = 'f', digits = digits)
macro <- function(name, value) paste0('\\newcommand{\\', name, '}{', value, '}')
stats <- c(
  macro('FullN', nrow(d)), macro('MainN', nrow(main)), macro('CompleteN', nrow(cc)),
  macro('ControlN', primary$n_control), macro('TreatmentN', primary$n_treatment),
  macro('ControlAssignedN', N0), macro('TreatmentAssignedN', N1),
  macro('ControlSuccessN', S0), macro('TreatmentSuccessN', S1),
  macro('ControlRate', fmt(100*primary$rate_control)),
  macro('TreatmentRate', fmt(100*primary$rate_treatment)),
  macro('EffectPP', fmt(100*primary$effect)), macro('SEPP', fmt(100*primary$hc1_se)),
  macro('CILowerPP', fmt(100*primary$ci95_lower)),
  macro('CIUpperPP', fmt(100*primary$ci95_upper)),
  macro('EffectDecimal', fmt(primary$effect, 4)),
  macro('InterceptDecimal', fmt(primary$intercept, 4)),
  macro('EffectRatio', fmt(primary$rate_treatment/primary$rate_control, 2)),
  macro('MissingN', M0+M1), macro('MissingControlN', M0), macro('MissingTreatmentN', M1),
  macro('MissingControlPct', fmt(100*M0/N0)), macro('MissingTreatmentPct', fmt(100*M1/N1)),
  macro('BoundsLowerPP', fmt(100*lower)), macro('BoundsUpperPP', fmt(100*upper)),
  macro('ZeroExcludedN', positive_time$n), macro('ZeroEffectPP', fmt(100*positive_time$effect)),
  macro('ZeroLowerPP', fmt(100*positive_time$ci95_lower)),
  macro('ZeroUpperPP', fmt(100*positive_time$ci95_upper)),
  macro('GridMinPP', fmt(100*min(sensitivity$effect))),
  macro('GridMaxPP', fmt(100*max(sensitivity$effect))),
  macro('GridMinCIPP', fmt(100*min(sensitivity$ci95_lower))))

group_table <- c('\\newcommand{\\GroupTable}{%',
  '\\begin{tabular}{lrr}\\toprule',
  ' & Control & ChatGPT assignment \\\\ \\midrule',
  sprintf('Main sample & %d & %d \\\\', N0, N1),
  sprintf('Both outcomes observed & %d & %d \\\\', primary$n_control, primary$n_treatment),
  sprintf('Missing at least one outcome & %d & %d \\\\', M0, M1),
  sprintf('Meet quality target & %d (%.1f\\%%) & %d (%.1f\\%%) \\\\',
    groups$quality_success_n[1], 100*groups$quality_rate[1],
    groups$quality_success_n[2], 100*groups$quality_rate[2]),
  sprintf('Meet time target & %d (%.1f\\%%) & %d (%.1f\\%%) \\\\',
    groups$time_success_n[1], 100*groups$time_rate[1],
    groups$time_success_n[2], 100*groups$time_rate[2]),
  sprintf('Meet both targets & %d (%.1f\\%%) & %d (%.1f\\%%) \\\\',
    S0, 100*primary$rate_control, S1, 100*primary$rate_treatment),
  '\\bottomrule\\end{tabular}}')
model_table <- c('\\newcommand{\\ModelTable}{%',
  '\\begin{tabular}{lrrrr}\\toprule',
  'Sample & $N$ & Difference (pp) & Robust SE & 95\\% CI \\\\ \\midrule',
  vapply(seq_len(nrow(models)), function(i) sprintf('%s & %d & %.1f & %.1f & [%.1f, %.1f] \\\\',
    if(i == 1) 'Primary' else 'Exclude zero minutes', models$n[i],
    100*models$effect[i], 100*models$hc1_se[i],
    100*models$ci95_lower[i], 100*models$ci95_upper[i]), character(1)),
  '\\bottomrule\\end{tabular}}')
grid_table <- c('\\newcommand{\\SensitivityTable}{%',
  '\\begin{tabular}{lrrr}\\toprule',
  'Minimum grade & 15 minutes & 20 minutes & 25 minutes \\\\ \\midrule',
  unlist(lapply(c(4.5, 5, 5.5), function(g) {
    z <- sensitivity[sensitivity$grade_cutoff == g, ]
    c(paste0(fmt(g), ' & ', paste(fmt(100*z$effect), collapse = ' & '), ' \\\\'),
      paste0(' & ', paste(sprintf('[%.1f, %.1f]',100*z$ci95_lower,100*z$ci95_upper),
        collapse = ' & '), ' \\\\'))
  })), '\\bottomrule\\end{tabular}}')
writeLines(c('% Generated by code/analyze_quality_speed.R; do not edit numerical results by hand.',
             stats, group_table, model_table, grid_table), 'final_report/results.tex')
writeLines(trimws(capture.output(sessionInfo()), which = 'right'),
           'results/final_R_session_info.txt')
print(groups, row.names = FALSE)
print(models, row.names = FALSE)
print(sensitivity, row.names = FALSE)
print(bounds, row.names = FALSE)
cat('Original quality-and-speed analysis and LaTeX tables generated.\n')
