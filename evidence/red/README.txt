Red-before-green evidence. Each file here is output captured before the matching implementation or fix existed
(or, where stated below, from a deliberately weakened copy of the finished code). Nothing is invented: if a red output
was not saved, it is listed under "Not kept".

Files:
a2_ledger_trust_red.txt
a3_compare_replay_red.txt
a5_supersede_red.txt
a6_overhead_script_red.txt
a6b_stale_drain_log_red.txt
a7_out_dir_red.txt
audit_fix1_uncovered_fault_and_all_na_red.txt
audit_fix2_min_trials_red.txt
blockers_review_red.txt
build_config_red.txt
c2_c8_red.txt
c6_c9_host_red.txt
c6_recorder_nodump_red.txt
c9_watch_args_red.txt
c_audit_analysers_first_run.txt
c_audit_compare_red.txt
c_audit_red.txt
c_fuzz_mutant_red.txt
c_hygiene_red.txt
c_mutation_check_red.txt
ci_matplotlib_red.txt
ci_no_sdk_red.txt
ci_red.txt
clock_rate_check_literal_red.txt
clock_rate_check_red.txt
compare_targets_nolimits_red.txt
compare_targets_red.txt
dashboard_red.txt
default_cases_red.txt
determinism_red.txt
figures_red.txt
full_suite_name_clash_red.txt
fuzz_verdict_red.txt
guest_config_red.txt
h1_exit_variant_red.txt
h1_lowprio_red.txt
h1_shm_target_red.txt
h1_stall_analysis_red.txt
h2_deps_red.txt
h2_more_red.txt
hardware_inherited_socket_red.txt
hardware_report_line_red.txt
hardware_target_red.txt
hp_clock_correction_red.txt
hp_docs_red.txt
hp_image_internal_disk_red.txt
hp_mount_readonly_red.txt
hp_netcheck_red.txt
hp_reach_check_red.txt
hp_static_fallback_red.txt
hp_wrapper_first_try_red.txt
inject_args_red.txt
internal_codes_red.txt
ledger_hash_required_red.txt
liveweb_red.txt
machine_paths_red.txt
mutation_copy_red.txt
overhead_error_detail_red.txt
overhead_slice_red.txt
priority_claims_red.txt
probe_summary_red.txt
public_wording_red.txt
qualified_fix_red.txt
readme_first_screen_red.txt
readme_legacy_link_red.txt
readme_red.txt
redteam_check_red.txt
rehearsal_gaps_red.txt
robustness_orphans_red.txt
robustness_part3_red.txt
robustness_reboot_proof_red.txt
robustness_reboot_script_red.txt
robustness_red.txt
robustness_settle_red.txt
robustness_sigint_launch_red.txt
rules_init_red.txt
run_folder_argument_red.txt
s1_red_rerun_from_ff697bd.txt
s4_liveview_red.txt
s6_blackbox_red.txt
s6_loader_red.txt
scratch_leak_red.txt
shell_scripts_fail_closed_red.txt
sigint_outer_red.txt
sigint_red.txt
soak_summary_red.txt
stale_claims_red.txt
stop_not_before_gauge_red.txt
stop_not_before_red.txt
summary_page_red.txt
supervisor_mutants_red.txt
test_import_path_red.txt
unfinished_campaign_red.txt
view_exit_code_red.txt
viewer_red.txt
withdrawn_clock_claim_red.txt
wording_guard_red.txt

Notes on how some red outputs were made:
  - viewer_red.txt, ci_red.txt, readme_first_screen_red.txt, redteam_check_red.txt: the check was run against a
    deliberately weakened or incomplete copy, so the failing output shows the test catches the fault.
  - c9_watch_args_red.txt, c6_recorder_nodump_red.txt: red output from the guest (QNX) run before the C fix.
    c6_c9_host_red.txt is the host-side red for the verdict script.
  - s1_red_rerun_from_ff697bd.txt: S1 re-run from reflog commit ff697bd.
  - wording_guard_red.txt: a re-run against commit 5215dd9 (the commit before the guard) with the new guard files copied in: the test that scans every tracked text file against a hashed list failed on three test files that spelled such words out (11 hits, printed as hash prefixes). The first capture printed the words themselves and was replaced.
    internal_codes_red.txt: the check for internal work-item codes in the README, docs and evidence notes failed with 51 hits.
    machine_paths_red.txt: the check that no shipped file names one user's home folder failed on scripts/fingerprint.ps1 (the repository path is now a required parameter).
    summary_page_red.txt: the check that no entry-form page exists in docs/ failed before the page was replaced by docs/summary.md.

Not kept: S2 (report), S3 (timeline) and the H1 probe target. Their tests and implementation went in one commit each
(f17ed6b, c01d1af, 547e51c) and no red output was saved at the time.
Commits b049852 .. 6c89008 are single commits with tests and implementation together.
