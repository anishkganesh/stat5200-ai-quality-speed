# Replicate Noy and Zhang (2023), Figure 1A and Supplementary Table S.1 col. 1.
# Run from the repository root: Rscript code/replicate_time.R
# Requires only base R. Original source: sources/code/4 - main text figures.do.
args <- commandArgs(trailingOnly = TRUE)
input <- if (length(args) >= 1L) args[1L] else 'data/derived/participants.csv'
outdir <- if (length(args) >= 2L) args[2L] else 'results'
tabledir <- file.path(outdir, 'tables')
figdir <- file.path(outdir, 'figures')
dir.create(tabledir, recursive = TRUE, showWarnings = FALSE)
dir.create(figdir, recursive = TRUE, showWarnings = FALSE)
options(digits = 16)
x <- read.csv(input, stringsAsFactors = FALSE)
required <- c('treatment','a_first','occupation','incentive_arm','time1','time2')
stopifnot(all(required %in% names(x)), nrow(x) == 453L,
          !anyNA(x[, required[1:4]]), all(x$treatment %in% 0:1),
          all(x$a_first %in% 0:1),
          setequal(unique(x$incentive_arm), c('linear','convex','exact')))
main <- x[x$incentive_arm != 'exact', ]
stopifnot(nrow(main) == 359L, sum(main$treatment == 0) == 187L,
          sum(main$treatment == 1) == 172L,
          sum(!is.na(main$time1)) == 347L, sum(!is.na(main$time2)) == 356L)

# The source excludes missing outcomes through regression listwise deletion.
# No grade, zero-time, or outlier exclusions are added to this time replication.
d <- main[complete.cases(main[, required]), ]
d$occupation <- factor(d$occupation, levels = sort(unique(main$occupation)))
d$a_first <- factor(d$a_first, levels = c(0,1))
d$incentive_arm <- factor(d$incentive_arm, levels = c('convex','linear'))
d$time_diff <- d$time2 - d$time1
fit <- lm(time_diff ~ treatment + occupation * a_first + incentive_arm, data = d)
X <- model.matrix(fit)
n <- nrow(X)
k <- fit$rank
stopifnot(n == 346L, k == ncol(X), k == 14L)

# Stata regress, robust uses HC1 = n/(n-k) * (X'X)^-1 X'diag(u^2)X (X'X)^-1.
bread <- solve(crossprod(X))
meat <- crossprod(X * as.numeric(residuals(fit)))
vcov_hc1 <- (n / (n-k)) * bread %*% meat %*% bread
b <- unname(coef(fit)['treatment'])
se <- sqrt(vcov_hc1['treatment','treatment'])
df <- n-k
t_stat <- b/se
p_value <- 2 * pt(-abs(t_stat), df = df)
ci_t <- b + c(-1,1) * qt(0.975, df = df) * se
ci_normal <- b + c(-1,1) * qnorm(0.975) * se

# Source lines 166-172: standardize by ALL observed main-sample baseline times,
# not by the 346 paired observations used in the regression.
pre_sd <- sd(main$time1, na.rm = TRUE)
pre_mean <- mean(main$time1, na.rm = TRUE)
standardized_b <- b/pre_sd
standardized_se <- se/pre_sd

# Source display sequence: raw values to .001, then standardized values to .01.
# No values here are rounding ties. The original figure prints the negative CI
# endpoints in reverse order; we store numeric lower/upper in conventional order.
figure_b <- round(round(b, 3)/pre_sd, 2)
figure_se <- round(round(se, 3)/pre_sd, 2)
figure_ci <- round(figure_b + c(-1,1) * 1.96 * figure_se, 2)

estimates <- data.frame(
  outcome = 'time2 - time1 (minutes)', n = n, controls_rank = k,
  residual_df = df, coefficient_minutes = b, robust_se_minutes = se,
  t_statistic = t_stat, p_value = p_value,
  ci95_t_lower_minutes = ci_t[1], ci95_t_upper_minutes = ci_t[2],
  ci95_normal_lower_minutes = ci_normal[1], ci95_normal_upper_minutes = ci_normal[2],
  baseline_sd_n = sum(!is.na(main$time1)), baseline_sd_minutes = pre_sd,
  coefficient_sd = standardized_b, robust_se_sd = standardized_se,
  figure_coefficient_sd = figure_b, figure_se_sd = figure_se,
  figure_ci95_lower_sd = figure_ci[1], figure_ci95_upper_sd = figure_ci[2])
write.csv(estimates, file.path(tabledir,'replication_estimates.csv'), row.names = FALSE)

# Source lines 220-252: means/SDs use available outcomes, but the figure's
# whiskers divide by total group N. Preserve this convention explicitly, and
# include the conventional nonmissing-N SE as a separately labeled reference.
means <- do.call(rbind, lapply(0:1, function(g) {
  z <- main[main$treatment == g, ]
  do.call(rbind, lapply(1:2, function(task) {
    values <- z[[paste0('time',task)]]
    observed <- values[!is.na(values)]
    m <- mean(observed); s <- sd(observed)
    author_se <- s/sqrt(nrow(z))
    observed_se <- s/sqrt(length(observed))
    data.frame(treatment = g, group = if(g == 0) 'Control' else 'ChatGPT treatment',
      task = task, assigned_n = nrow(z), observed_n = length(observed),
      mean_minutes = m, sd_minutes = s, authors_plot_se = author_se,
      authors_plot_ci95_lower = m-1.96*author_se,
      authors_plot_ci95_upper = m+1.96*author_se,
      observed_n_se = observed_se,
      observed_n_ci95_lower = m-1.96*observed_se,
      observed_n_ci95_upper = m+1.96*observed_se)
  }))
}))
write.csv(means, file.path(tabledir,'replication_means.csv'), row.names = FALSE)

# Published numerical benchmarks: Supplementary Table S.1 col.1 and Figure1A.
comparison <- data.frame(
  source = c(rep('Supplementary Table S.1, column 1',3), rep('Figure 1A',3)),
  measure = c('Treatment coefficient (minutes)','Robust standard error (minutes)',
              'Regression observations','Treatment coefficient (SD)',
              '95% CI lower endpoint (SD)','95% CI upper endpoint (SD)'),
  published = c(-10.842,1.382,346,-0.75,-0.95,-0.55),
  reproduced = c(round(b,3),round(se,3),n,figure_b,figure_ci[1],figure_ci[2]))
comparison$matches_published_precision <- comparison$published == comparison$reproduced
write.csv(comparison, file.path(tabledir,'replication_comparison.csv'), row.names = FALSE)
if (!all(comparison$matches_published_precision)) {
  stop('A published benchmark differs; inspect replication_comparison.csv before reporting success.')
}

# R-generated figure with the authors' sample and plotted interval convention.
plot_figure <- function() {
  par(mar=c(4.2,4.6,4.0,1.0), mgp=c(2.8,0.8,0), family='sans', las=1)
  plot(NA, xlim=c(0.70,2.30), ylim=c(10,36), xaxs='i', yaxs='i',
       xaxt='n', yaxt='n', xlab='', ylab='Self-reported task time (minutes)', bty='l')
  abline(h=seq(10,35,5), col='#E8E8E8', lwd=0.6)
  axis(1, at=c(1,2), labels=c('First task (pre-treatment)','Second task (post-treatment)'), tick=FALSE)
  axis(2, at=seq(10,35,5))
  for(g in 0:1) {
    z <- means[means$treatment == g, ]
    xp <- z$task + if(g == 0) 0.01 else -0.01
    color <- if(g == 0) '#333333' else '#0C8D6B'
    lines(xp,z$mean_minutes,col=color,lty=if(g==0)2 else 1,lwd=2)
    arrows(xp,z$authors_plot_ci95_lower,xp,z$authors_plot_ci95_upper,
           angle=90,code=3,length=0.045,col=color,lwd=1.2)
    points(xp,z$mean_minutes,pch=if(g==0)0 else 17,col=color,cex=1.2,lwd=1.5)
    text(xp + if(g==0) 0.06 else -0.06,z$mean_minutes,
         labels=sprintf('%.2f',z$mean_minutes),
         pos=if(g==0)4 else 2,offset=0.3,col=color,cex=0.9)
  }
  legend('bottomleft',legend=c('ChatGPT treatment','Control'),
         col=c('#0C8D6B','#333333'),pch=c(17,0),lty=c(1,2),lwd=2,bty='n',cex=0.9)
  title('Replication of Figure 1A: completion time',line=2.1,cex.main=1.05)
  mtext(sprintf('Adjusted effect: %.2f minutes | Published display: %.2f SD (95%% CI [%.2f, %.2f])',
                b,figure_b,figure_ci[1],figure_ci[2]),side=3,line=0.7,cex=0.8)
  mtext('Noy and Zhang (2023). Whiskers follow the authors\' plotting convention; see README.',
        side=1,line=2.8,cex=0.68)
}
svg(file.path(figdir,'figure1a_replication.svg'),width=9,height=5.5,bg='white')
plot_figure(); invisible(dev.off())
png(file.path(figdir,'figure1a_replication.png'),width=1800,height=1100,res=200,type='cairo',bg='white')
plot_figure(); invisible(dev.off())
writeLines(trimws(capture.output(sessionInfo()), which='right'),
           file.path(outdir,'replication_R_session_info.txt'))

post_control <- means$mean_minutes[means$treatment==0 & means$task==2]
post_treatment <- means$mean_minutes[means$treatment==1 & means$task==2]
paired_control <- mean(d$time_diff[d$treatment==0])
paired_treatment <- mean(d$time_diff[d$treatment==1])
interpretation <- data.frame(
  control_post_mean_minutes=post_control, treatment_post_mean_minutes=post_treatment,
  raw_post_difference_minutes=post_treatment-post_control,
  adjusted_reduction_as_percent_control_post=-100*b/post_control,
  paired_control_mean_change_minutes=paired_control,
  paired_treatment_mean_change_minutes=paired_treatment,
  unadjusted_paired_difference_in_changes_minutes=paired_treatment-paired_control)
write.csv(interpretation,file.path(tabledir,'replication_interpretation.csv'),row.names=FALSE)
print(estimates,row.names=FALSE)
print(comparison,row.names=FALSE)
cat('Figure 1A and Table S.1 completion-time targets match published numerical precision.\n')

# Save the interpretation from calculated values, so it stays synchronized on reruns.
summary_lines <- c(
  '# Completion-time replication',
  '',
  'The Figure 1A completion-time result and its unstandardized counterpart in Supplementary Table S.1, column 1, match at the precision reported in the paper.',
  '',
  '| Quantity | Published | Replicated |',
  '| --- | ---: | ---: |',
  sprintf('| Treatment effect (minutes) | -10.842 | %.3f |', b),
  sprintf('| Robust standard error (minutes) | 1.382 | %.3f |', se),
  sprintf('| Regression observations | 346 | %d |', n),
  sprintf('| Figure 1A effect (baseline SD units) | -0.75 | %.2f |', figure_b),
  sprintf('| Figure 1A 95%% interval (endpoints ordered low to high) | [-0.95, -0.55] | [%.2f, %.2f] |', figure_ci[1], figure_ci[2]),
  '',
  '## Interpretation',
  '',
  sprintf('Assignment to the ChatGPT treatment reduced completion time by an estimated %.2f minutes, after accounting for baseline performance, occupation-by-task-order differences, and incentive arm. The robust 95%% t interval is [%.2f, %.2f] minutes (p < 0.001). The estimated reduction is approximately %.1f%% of the control group\'s second-task mean.', b*-1, ci_t[1], ci_t[2], -100*b/post_control),
  '',
  sprintf('On the second task, the control group averaged %.2f minutes and the ChatGPT group averaged %.2f minutes. Their raw difference is %.2f minutes. This raw comparison differs from the adjusted regression estimate because the regression compares within-person changes and includes controls.', post_control, post_treatment, post_control-post_treatment),
  '',
  '## Method and matching details',
  '',
  sprintf('The main incentive sample contains %d participants. The time regression uses %d with both task times observed (%d control and %d treatment). It regresses second-task minus first-task time on randomized assignment, occupation interacted with task order, and incentive arm. HC1 robust standard errors use the n/(n-k) adjustment, with %d fitted coefficients and %d residual degrees of freedom.', nrow(main), n, sum(d$treatment==0), sum(d$treatment==1), k, df),
  '',
  sprintf('The unrounded R estimate is %.12f minutes (SE %.12f). Dividing by the baseline SD of %.12f minutes, computed using all %d observed baseline times, gives %.12f SD (SE %.12f).', b, se, pre_sd, sum(!is.na(main$time1)), standardized_b, standardized_se),
  '',
  '- Figure labels follow the authors\' rounding sequence: round the minute estimate and SE to three decimals, divide by the baseline SD, round to two decimals, then construct the displayed interval with 1.96. The original prints the negative interval in reverse order; this repository orders endpoints low to high.',
  '- Plotted means use all available time observations for each task. The authors\' whiskers divide each SD by the square root of the assigned group count, even with missing times. The figure preserves that convention; the means CSV also supplies intervals using observed outcome counts. These conventions do not change the regression or its robust SE.',
  '- Exact agreement means equality at published numerical precision. This is an R reimplementation with an independent Python check, not a claim of identical software output or pixel-for-pixel graphics. Unrounded original Stata estimates were not available for a bit-for-bit comparison.',
  '',
  '## Scope',
  '',
  'This script estimates the effect of randomized access/instructions on self-reported time in this professional-writing experiment. It does not estimate the effect of actual use or replicate the paper\'s evaluator-level quality regression. The separate original joint quality-and-speed analysis is in code/analyze_quality_speed.R and final_report/main.pdf. The paper\'s broader quality findings should be identified as the authors\' findings when discussed.',
  '',
  '## Sources and outputs',
  '',
  '- [Noy and Zhang (2023), author-hosted manuscript, Figure 1A](https://shakkednoy.com/Noy%20Zhang%20NBER%20SI.pdf#page=12).',
  '- [Supplementary Materials, Table S.1, printed p. 107](https://shakkednoy.com/ChatGPT_SM.pdf#page=108).',
  '- [Public replication package](https://osf.io/xd7qw/); the pinned main-figure source specifies the model at lines 140-172 and plotting rules at lines 220-252 and 298-336.',
  '- [Estimates](tables/replication_estimates.csv), [published comparison](tables/replication_comparison.csv), [plotted values](tables/replication_means.csv), and [independent verification](replication_verification.json).',
  '',
  '![Completion-time replication](figures/figure1a_replication.png)',
  '',
  '<!-- Generated by code/replicate_time.R from the current data. -->'
)
writeLines(summary_lines, file.path(outdir,'replication_summary.md'))
