"""Independent Figure 1A check: translate source exclusions, fit NumPy OLS/HC1.

Rebuilds the sample from raw inputs, fits NumPy OLS/HC1, then optionally checks R.
Writes one verification JSON; never changes raw data, prepared data, or R outputs.
"""
from pathlib import Path
import json
import argparse
from statistics import NormalDist
import hashlib
import math
import re
import sys
import numpy as np
import pandas as pd

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1],
                    help='Repository root (default: parent of code folder).')
parser.add_argument('--output-dir', type=Path,
                    help='Verification output folder (default: results).')
parser.add_argument('--skip-r-comparison', action='store_true',
                    help='Compute independent results before inspecting R output.')
args = parser.parse_args()
REPO = args.repo.resolve()
HERE = (args.output_dir or REPO / 'results').resolve()
HERE.mkdir(parents=True, exist_ok=True)
RAW = REPO / 'data/raw'
SOURCE = REPO / 'sources/code'
manifest = json.loads((REPO / 'sources/manifest.json').read_text())
source_hashes = {}
for entry in manifest['files']:
    actual = hashlib.sha256((REPO / entry['path']).read_bytes()).hexdigest()
    assert actual == entry['sha256'], entry['path']
    source_hashes[entry['path']] = actual
clean_text = (SOURCE / '2 - clean.do').read_text()
model_text = (SOURCE / '4 - main text figures.do').read_text()
assert "reg `outcome'_diff treatment i.occnum##i.a_first i.incentivenum `restriction', robust" in model_text
assert "quietly su `outcome'1 `restriction'" in model_text
assert "gen time`n' = brainstorming`n'+roughdraft`n'+editing`n'+other`n'" in clean_text

# Survey includes text columns; read only design, inclusion, and time components.
required = {'prolific_pid','startdate','finished','consent','consent_exact',
            'treatment','occupation','a_first','incentive_arm'}
required |= {f'time{j}_{k}' for j in [1,2] for k in [4,5,6,7]}
survey = pd.read_csv(RAW / 'fullsurvey.csv', encoding='latin1',
                     usecols=lambda column: column.lower() in required,
                     low_memory=False)
survey.columns = survey.columns.str.lower()
flow = []
def checkpoint(label, frame):
    flow.append({'step':label, 'rows':len(frame),
                 'unique_participants':int(frame.prolific_pid.nunique())})
checkpoint('Raw survey', survey)
survey = survey[survey.finished != 0].copy()
checkpoint('Drop unfinished', survey)
survey = survey[(survey.consent != 2) & (survey.consent_exact != 2)].copy()
checkpoint('Drop explicit nonconsent', survey)
survey = survey.sort_values(['prolific_pid','startdate']).drop_duplicates('prolific_pid')
checkpoint('First response per participant', survey)

# Constants are read from the original exclusions, not rewritten or printed.
manual = []
for line in clean_text.splitlines():
    if re.match(r'(gen (plagiarism|empty|gradedfirst)|replace multiplesurveys)\s*=',line):
        manual.extend(re.findall(r'prolific_pid=="([a-f0-9]+)"',line))
assert len(set(manual)) == 6
survey = survey[~survey.prolific_pid.isin(manual)].copy()
checkpoint('Drop authors manual exclusions', survey)

quality = []
for filename in ['grading.xlsx','grading_retry.xlsx']:
    q = pd.read_excel(RAW / filename, usecols=['prolific_pid','qcheck'])
    q.loc[q.qcheck == 3,'qcheck'] = 1
    q = q[~q.prolific_pid.isin(['','1','2','3','4'])]
    q = q.groupby('prolific_pid', as_index=False).qcheck.agg(['min','max']).reset_index()
    quality.append(q)
quality = pd.concat(quality,ignore_index=True)
assert not quality.groupby('prolific_pid')[['min','max']].nunique().gt(1).any().any()
quality = quality.drop_duplicates('prolific_pid')
survey = survey.merge(quality,on='prolific_pid',how='left',validate='one_to_one')
quality_failure = (survey['max'].notna() & (survey['max'] > 1)) | (survey['min'] < 1)
survey = survey[~quality_failure].copy()
checkpoint('Drop authors first-task quality failures', survey)

grading = pd.read_csv(RAW / 'grading_long_complete.csv',encoding='latin1',
                       usecols=lambda column: column.lower() in ['grader_id','startdate'])
grading.columns = grading.columns.str.lower()
grading['grade_day'] = pd.to_datetime(grading.startdate.str.slice(0,10),format='%Y-%m-%d')
first_grade = grading.groupby('grader_id').grade_day.min()
survey['task_day'] = pd.to_datetime(survey.startdate.str.slice(0,10),format='%Y-%m-%d')
survey['first_grade_day'] = survey.prolific_pid.map(first_grade)
survey = survey[~(survey.task_day > survey.first_grade_day)].copy()
checkpoint('Drop previous graders', survey)
assert len(survey) == 453 and survey.prolific_pid.is_unique

# Explicit chained addition reproduces Stata missing arithmetic.
for j in [1,2]:
    survey[f'time{j}'] = (survey[f'time{j}_4'] + survey[f'time{j}_5']
                         + survey[f'time{j}_6'] + survey[f'time{j}_7'])
assert survey.treatment.isin([0,1]).all()
assert survey.a_first.isin([0,1]).all()
assert set(survey.incentive_arm) == {'convex','exact','linear'}
core = ['treatment','a_first','occupation','incentive_arm','time1','time2']
prepared = pd.read_csv(REPO / 'data/derived/participants.csv',usecols=core)
pd.testing.assert_frame_equal(survey[core].sort_values(core).reset_index(drop=True),
                              prepared[core].sort_values(core).reset_index(drop=True),
                              check_dtype=False,check_exact=True)
main = survey[survey.incentive_arm != 'exact'].copy()
assert len(main) == 359
main['change'] = main.time2-main.time1
reg = main.dropna(subset=['change','treatment','occupation','a_first','incentive_arm'])
assert len(reg) == 346
assert main.time1.count() == 347
assert main.time2.count() == 356

# Treatment coding matches Stata factor-variable full interactions; all 12
# occupation-order cells exist. Treatment/incentive add two more parameters.
occupation_levels = sorted(reg.occupation.unique())
incentive_levels = sorted(reg.incentive_arm.unique())
assert len(occupation_levels) == 6 and len(incentive_levels) == 2
names = ['intercept','treatment']
columns = [np.ones(len(reg)),reg.treatment.to_numpy()]
for level in occupation_levels[1:]:
    names.append('occupation='+level)
    columns.append(reg.occupation.eq(level).to_numpy(dtype=float))
names.append('a_first')
columns.append(reg.a_first.to_numpy())
for level in occupation_levels[1:]:
    names.append('occupation='+level+':a_first')
    columns.append(reg.occupation.eq(level).to_numpy()*reg.a_first.to_numpy())
for level in incentive_levels[1:]:
    names.append('incentive_arm='+level)
    columns.append(reg.incentive_arm.eq(level).to_numpy(dtype=float))
X = np.column_stack(columns)
y = reg.change.to_numpy()
coef, _, rank, _ = np.linalg.lstsq(X,y,rcond=None)
n,k = X.shape
assert rank == k == 14
residual = y-X@coef
inverse = np.linalg.inv(X.T@X)
meat = (X*residual[:,None]).T@(X*residual[:,None])
hc1 = n/(n-k)*inverse@meat@inverse
assert np.max(np.abs(X.T@residual)) < 1e-9
beta = float(coef[1])
se = float(np.sqrt(hc1[1,1]))

# A second calculation uses Frisch-Waugh-Lovell residualization and the
# scalar treatment influence expression, independently of the matrix sandwich.
Z = np.delete(X,1,axis=1)
treat_resid = X[:,1]-Z@np.linalg.lstsq(Z,X[:,1],rcond=None)[0]
y_resid = y-Z@np.linalg.lstsq(Z,y,rcond=None)[0]
fwl_beta = float(treat_resid@y_resid/(treat_resid@treat_resid))
fwl_residual = y_resid-fwl_beta*treat_resid
fwl_se = float(np.sqrt(n/(n-k)*np.sum((treat_resid*fwl_residual)**2)/(treat_resid@treat_resid)**2))
assert abs(beta-fwl_beta) < 1e-11 and abs(se-fwl_se) < 1e-11
sd = float(main.time1.std(ddof=1))
std_beta, std_se = beta/sd,se/sd

def ci(b,s,critical=1.96):
    return [float(b-critical*s),float(b+critical*s)]

# Exact finite-df t CI (Stata regression table); Figure 1A instead uses1.96.
# Smooth t-density integrated with Simpson's rule, bisection in [1,3].
def t_cdf_positive(x,df,steps=8192):
    grid = np.linspace(0.0,x,steps+1)
    c = math.exp(math.lgamma((df+1)/2)-math.lgamma(df/2))/math.sqrt(df*math.pi)
    density = c*np.exp(-(df+1)/2*np.log1p(grid*grid/df))
    return .5 + (x/steps)/3*(density[0]+density[-1]+4*density[1:-1:2].sum()+2*density[2:-1:2].sum())
lower,upper = 1.,3.
for _ in range(60):
    mid=(lower+upper)/2
    if t_cdf_positive(mid,n-k) < .975:
        lower=mid
    else:
        upper=mid
tcrit=(lower+upper)/2
assert abs(t_cdf_positive(tcrit,n-k,4096)-.975) < 1e-12

# Check Stata float storage explicitly. insheet/destring storage may vary,
# so compare both the full data and the variables used in this regression.
float_component_error = 0.0
float_total_error = 0.0
float_times = {}
for task in [1,2]:
    components = survey[[f'time{task}_{part}' for part in [4,5,6,7]]].to_numpy()
    components32 = components.astype(np.float32).astype(float)
    float_component_error = max(float_component_error, float(np.nanmax(np.abs(components32-components))))
    totals32 = components32.sum(axis=1).astype(np.float32).astype(float)
    float_times[task] = pd.Series(totals32,index=survey.index)
    float_total_error = max(float_total_error, float(np.nanmax(np.abs(totals32-survey[f'time{task}']))))
float_change = (float_times[2].loc[reg.index]-float_times[1].loc[reg.index]).to_numpy().astype(np.float32).astype(float)
float_change_error = float(np.max(np.abs(float_change-y)))
main_float_time_error = max(float(np.nanmax(np.abs(float_times[task].loc[main.index]-main[f'time{task}']))) for task in [1,2])
float_pre_sd = float(float_times[1].loc[main.index].std(ddof=1))
float_coef = np.linalg.lstsq(X,float_change,rcond=None)[0]
float_residual = float_change-X@float_coef
float_hc1 = n/(n-k)*inverse@((X*float_residual[:,None]).T@(X*float_residual[:,None]))@inverse
float_beta_error = float(abs(float_coef[1]-beta))
float_se_error = float(abs(np.sqrt(float_hc1[1,1])-se))
assert main_float_time_error == float_change_error == float_beta_error == float_se_error == 0.0
assert float_pre_sd == sd

# Student-t tail integration supplies an independent check of R's p-value.
# Transform x in [abs(t), infinity) into z=1/x on a finite interval and use
# Gauss-Legendre quadrature; compare 128 and 256 nodes for numerical stability.
def two_sided_t_pvalue(t, df, nodes):
    point, weight = np.polynomial.legendre.leggauss(nodes)
    limit = 1/abs(t)
    z = (point+1)*limit/2
    log_constant = math.lgamma((df+1)/2)-math.lgamma(df/2)-.5*math.log(df*math.pi)
    transformed = np.exp(log_constant-(df+1)/2*np.log1p(1/(z*z*df))-2*np.log(z))
    return float(limit*(weight@transformed))
t_stat = beta/se
p_value = two_sided_t_pvalue(t_stat,n-k,256)
p_check = two_sided_t_pvalue(t_stat,n-k,128)
assert abs(p_value-p_check)/p_value < 1e-10
normal_critical = NormalDist().inv_cdf(.975)

# No rounding boundary is near these values, so Python/Stata rounding agrees.
display_coef = round(round(beta,3)/sd,2)
display_se = round(round(se,3)/sd,2)
display_ci = [round(v,2) for v in ci(display_coef,display_se)]
means=[]
for treatment in [0,1]:
    group = main[main.treatment == treatment]
    for outcome in ['time1','time2']:
        values = group[outcome].dropna()
        s = float(values.std(ddof=1))
        m = float(values.mean())
        means.append({'treatment':treatment,'outcome':outcome,
                      'assigned_n':len(group),'observed_n':len(values),
                      'mean':m,'sd':s,
                      'figure_whisker_se':s/math.sqrt(len(group)),
                      'figure_whisker_ci95':ci(m,s/math.sqrt(len(group))),
                      'observed_n_mean_se':s/math.sqrt(len(values)),
                      'paired_n':int(reg[reg.treatment == treatment].shape[0]),
                      'paired_sample_mean':float(reg.loc[reg.treatment == treatment,outcome].mean())})
# Now, and only now, read the R outputs for cross-language comparison.
r_comparison = {'performed':False}
if not args.skip_r_comparison:
    estimate = pd.read_csv(REPO/'results/tables/replication_estimates.csv').iloc[0]
    estimates_expected = {
        'n':n,'controls_rank':k,'residual_df':n-k,
        'coefficient_minutes':beta,'robust_se_minutes':se,
        't_statistic':t_stat,'p_value':p_value,
        'ci95_t_lower_minutes':ci(beta,se,tcrit)[0],
        'ci95_t_upper_minutes':ci(beta,se,tcrit)[1],
        'ci95_normal_lower_minutes':ci(beta,se,normal_critical)[0],
        'ci95_normal_upper_minutes':ci(beta,se,normal_critical)[1],
        'baseline_sd_n':int(main.time1.count()),'baseline_sd_minutes':sd,
        'coefficient_sd':std_beta,'robust_se_sd':std_se,
        'figure_coefficient_sd':display_coef,'figure_se_sd':display_se,
        'figure_ci95_lower_sd':display_ci[0],'figure_ci95_upper_sd':display_ci[1]}
    estimate_differences = {name:abs(float(estimate[name])-value)
                            for name,value in estimates_expected.items()}
    assert max(estimate_differences.values()) < 1e-10
    p_relative_error = abs(float(estimate.p_value)-p_value)/p_value
    assert p_relative_error < 1e-10

    r_means = pd.read_csv(REPO/'results/tables/replication_means.csv')
    mean_differences=[]
    for values in means:
        task=int(values['outcome'][-1])
        r_row=r_means[(r_means.treatment==values['treatment']) & (r_means.task==task)]
        assert len(r_row)==1
        r_row=r_row.iloc[0]
        expected={'assigned_n':values['assigned_n'],'observed_n':values['observed_n'],
                  'mean_minutes':values['mean'],'sd_minutes':values['sd'],
                  'authors_plot_se':values['figure_whisker_se'],
                  'authors_plot_ci95_lower':values['figure_whisker_ci95'][0],
                  'authors_plot_ci95_upper':values['figure_whisker_ci95'][1],
                  'observed_n_se':values['observed_n_mean_se'],
                  'observed_n_ci95_lower':ci(values['mean'],values['observed_n_mean_se'])[0],
                  'observed_n_ci95_upper':ci(values['mean'],values['observed_n_mean_se'])[1]}
        mean_differences.extend(abs(float(r_row[name])-value) for name,value in expected.items())
    assert max(mean_differences)<1e-10

    interpretation = pd.read_csv(REPO/'results/tables/replication_interpretation.csv').iloc[0]
    control_post=float(main.loc[main.treatment==0,'time2'].mean())
    treated_post=float(main.loc[main.treatment==1,'time2'].mean())
    control_change=float(reg.loc[reg.treatment==0,'change'].mean())
    treated_change=float(reg.loc[reg.treatment==1,'change'].mean())
    interpretation_expected={'control_post_mean_minutes':control_post,
        'treatment_post_mean_minutes':treated_post,
        'raw_post_difference_minutes':treated_post-control_post,
        'adjusted_reduction_as_percent_control_post':-100*beta/control_post,
        'paired_control_mean_change_minutes':control_change,
        'paired_treatment_mean_change_minutes':treated_change,
        'unadjusted_paired_difference_in_changes_minutes':treated_change-control_change}
    interpretation_difference=max(abs(float(interpretation[name])-value)
                                   for name,value in interpretation_expected.items())
    assert interpretation_difference<1e-10
    benchmarks=pd.read_csv(REPO/'results/tables/replication_comparison.csv')
    expected_display=np.array([round(beta,3),round(se,3),n,display_coef,*display_ci])
    assert np.array_equal(benchmarks.reproduced.to_numpy(),expected_display)
    assert np.array_equal(benchmarks.published.to_numpy(),expected_display)
    assert benchmarks.matches_published_precision.all()
    r_comparison={'performed':True,'estimate_fields_checked':len(estimates_expected),
        'estimate_max_absolute_error':max(estimate_differences.values()),
        'estimate_field_absolute_errors':estimate_differences,
        'pvalue_relative_error':p_relative_error,
        'means_fields_checked':len(mean_differences),
        'means_max_absolute_error':max(mean_differences),
        'interpretation_fields_checked':len(interpretation_expected),
        'interpretation_max_absolute_error':interpretation_difference,
        'published_benchmarks_matched':len(expected_display)}

results = {
    'independence':'Independent raw-source reconstruction and NumPy fit are completed before optional R-output comparison.',
    'model':'time2-time1 ~ treatment + C(occupation)*C(a_first) + C(incentive_arm)',
    'time_definition':'Sum of self-reported brainstorming, rough-draft, editing, other minutes; any missing component makes total missing.',
    'sample_flow':flow,
    'full_n':len(survey),'main_n':len(main),'regression_n':n,'rank':int(rank),'residual_df':n-k,
    'main_pre_observed':int(main.time1.count()),'main_post_observed':int(main.time2.count()),
    'main_treatment_counts':{str(int(g)):int(v) for g,v in main.treatment.value_counts().items()},
    'paired_treatment_counts':{str(int(g)):int(v) for g,v in reg.treatment.value_counts().items()},
    'pre_time_sd_all_observed_main':sd,
    'pre_time_sd_regression_sample_for_comparison_only':float(reg.time1.std(ddof=1)),
    'coefficient_minutes':beta,'HC1_SE_minutes':se,
    't_statistic':t_stat,'p_value':p_value,'ci95_normal_quantile_minutes':ci(beta,se,normal_critical),'ci95_literal_1_96_minutes':ci(beta,se),'t_critical_df_resid':tcrit,'ci95_t_minutes':ci(beta,se,tcrit),
    'standardized_coefficient':std_beta,'standardized_HC1_SE':std_se,
    'ci95_normal_standardized':ci(std_beta,std_se),'ci95_t_standardized':ci(std_beta,std_se,tcrit),
    'authors_display':{'coefficient':display_coef,'SE':display_se,
                       'ci95_sorted':display_ci,'ci95_source_order_for_negative':[display_ci[1],display_ci[0]]},
    'raw_main_group_means':means,
    'naive_unadjusted_change_difference':float(reg.loc[reg.treatment==1,'change'].mean()-reg.loc[reg.treatment==0,'change'].mean()),
    'checks':{'raw_prepared_six_fields_match_exactly':True,
              'FWL_coefficient_error':abs(beta-fwl_beta),'FWL_HC1_SE_error':abs(se-fwl_se),
              'OLS_normal_equations_max_error':float(np.max(np.abs(X.T@residual))),
              'all_input_hashes_match_manifest':True,
              'Stata_float_component_max_error':float_component_error,
              'Stata_float_total_max_error':float_total_error,
              'Stata_float_change_max_error':float_change_error,
              'Stata_float_main_time_max_error':main_float_time_error,
              'Stata_float_main_pre_sd_error':abs(float_pre_sd-sd),
              'Stata_float_coefficient_error':float_beta_error,
              'Stata_float_HC1_SE_error':float_se_error},
    'R_comparison':r_comparison,
    'input_sha256':source_hashes,
    'versions':{'python':sys.version.split()[0],'numpy':np.__version__,'pandas':pd.__version__},
}
(HERE/'replication_verification.json').write_text(json.dumps(results,indent=2)+'\n', encoding='utf-8')
print(json.dumps({key:results[key] for key in ['full_n','main_n','regression_n','rank','residual_df','main_pre_observed','main_post_observed','paired_treatment_counts','pre_time_sd_all_observed_main','coefficient_minutes','HC1_SE_minutes','ci95_literal_1_96_minutes','ci95_t_minutes','standardized_coefficient','standardized_HC1_SE','ci95_normal_standardized','authors_display','checks','R_comparison']},indent=2))
