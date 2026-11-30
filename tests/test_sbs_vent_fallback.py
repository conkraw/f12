from style_assert_helpers import without_style_tags
"""6.123: dated SBS with a 48-hour window and invasive-mode exception.

All source fragments and archive data in this module are synthetic.
"""
from copy import deepcopy
from datetime import datetime, timedelta
from io import BytesIO
import json
import pytest
from pypdf import PdfReader
from cryptography.fernet import Fernet

from importing import import_sections
from models import (new_sheet, new_vault, validate_sheet, automatic_vitals,
                    apply_respiratory, upgrade_vault, SCHEMA_VERSION)
from sbs import (parse_sbs, validate_sbs, sbs_display_rows, recognized_vent_mode,
                 latest_available_sbs, validate_last_available)
from lab_windows import EASTERN, display_clock
from ventilator_modes import MODE_SPECS
from exports import handoff_text, handoff_html, handoff_pdf, handoffs_pdf
from security import generate_key, seal_vault, open_vault
from test_callbacks import app, open_room

NOW = datetime(2026, 11, 9, 16, 0, tzinfo=EASTERN)
PC = 'Pressure Control - Intermittent Mandatory Ventilation'
SAMPLE = 'Target Arousal Level:\nSBS Last 24 Hours:\nLast SBS Ever: Target Arousal Level (SBS): SBS -1 [11/06/2026 08:00]'


def block(key, body):
    return key * 24 + '\n' + body + '\n' + key * 24


def imported(k=SAMPLE, mode=PC, old=None, d=None, c_extra='', extra=''):
    text = block('k', k) if k is not None else ''
    if mode is not None:
        text += '\n' + block('c', 'Invasive Ventilation:\nMode: Vent Mode: ' + mode + '\n' + c_extra)
    if d is not None:
        text += '\n' + block('d', 'Non-invasive Ventilation:\n' + d)
    text += extra
    with display_clock(NOW):
        result = import_sections(old or new_sheet('P4102'), text, new_vault()['settings'])
    assert not result.errors, result.errors
    validate_sheet(result.sheet)
    return result.sheet


def neuro(sheet, at=NOW):
    with display_clock(at):
        return automatic_vitals(sheet).get('Neurologic', '')


@pytest.mark.parametrize('mode', list(MODE_SPECS))
def test_only_invasive_user_supplied_modes_allow_a_target_older_than_48_hours(mode):
    sheet = imported(mode=mode)
    if MODE_SPECS[mode][2]:
        assert recognized_vent_mode(sheet) == ''
        assert neuro(sheet).startswith('Sedation Monitoring\nSBS: None')
    else:
        assert recognized_vent_mode(sheet) == mode
        assert neuro(sheet).startswith('Sedation Monitoring\nSBS target: -1 [11/06/2026 08:00]')
    assert sheet['sbs_observations']['readings'] == []
    assert sheet['sbs_observations']['source_window']['value'] == ''


@pytest.mark.parametrize('mode', sorted({v[0] for v in MODE_SPECS.values() if not v[2]} | {
    'PC', 'VC', 'PC - IMV', 'PC - CMV', 'VC - IMV', 'VC - CMV', 'PS - CPAP',
    'Volume Targeted PC - IMV', 'Volume Targeted PC - CMV', 'Volume Targeted PC - PS',
    'Pressure Control', 'Volume Control', 'Pressure Regulated Volume Control'}))
def test_display_abbreviations_and_existing_generic_families_are_supported(mode):
    assert 'SBS target: -1 [11/06/2026 08:00]' in neuro(imported(mode=mode))


@pytest.mark.parametrize('mode', ['BiLevel NIV', 'BiPAP', 'CPAP NIV', 'AVAPS NIV', 'NAVA NIV', 'Bubble CPAP', 'CPAP Therapeutic Intermittent'])
def test_noninvasive_aliases_do_not_allow_a_target_older_than_48_hours(mode):
    sheet = imported(mode=mode)
    assert not recognized_vent_mode(sheet)
    assert neuro(sheet).startswith('Sedation Monitoring\nSBS: None')


@pytest.mark.parametrize('mode', ['', 'None', 'No data recorded', 'Unknown mode', 'HFNC', 'Nasal cannula', 'Room air', 'Off'])
def test_empty_placeholder_oxygen_and_unknown_mode_do_not_allow_history(mode):
    assert neuro(imported(mode=mode)).startswith('Sedation Monitoring\nSBS: None')


@pytest.mark.parametrize('delivery', ['High flow nasal cannula', 'Nasal cannula', 'Trach tube', 'Endotracheal tube', 'Other (Comment) (HME)'])
def test_delivery_label_without_a_mode_cannot_enable_history(delivery):
    sheet = imported(mode=None, d='O2 Delivery Method: ' + delivery)
    assert not recognized_vent_mode(sheet)
    assert neuro(sheet).startswith('Sedation Monitoring\nSBS: None')


def test_pressure_inferred_bipap_without_mode_cannot_enable_history():
    d='Total Inspiratory Pressure (cm H2O): 12 cmH20\nExpiratory Positive Airway Pressure (EPAP) (cmH20): 6 cmH20'
    sheet=imported(mode='', d=d)
    assert sheet['noninvasive'][0]['pressure_inferred']
    assert neuro(sheet).startswith('Sedation Monitoring\nSBS: None')


@pytest.mark.parametrize('mode', ['(S) ' + PC, '(s) PC - IMV'])
def test_epic_changed_setting_marker_not_part_of_mode(mode):
    assert 'SBS target: -1 [11/06/2026 08:00]' in neuro(imported(mode=mode))


@pytest.mark.parametrize('flag', ['No', 'Off', 'False'])
def test_explicit_ventilator_off_blocks_historical_score(flag):
    sheet=imported(c_extra='Ventilator On: ' + flag)
    assert not recognized_vent_mode(sheet)
    assert neuro(sheet).startswith('Sedation Monitoring\nSBS: None')


@pytest.mark.parametrize('value', [-3,-2,-1,0,1,2])
def test_recent_dated_value_displays_with_or_without_ventilation(value):
    for mode in (PC, ''):
        s=imported(k=f'SBS Last 24 Hours: SBS {value} [11/09/2026 15:00]\nLast SBS Ever: SBS 2 [11/06/2026 08:00]', mode=mode)
        assert neuro(s).startswith(f'Sedation Monitoring\nSBS: {value} [11/09/2026 15:00]')
        assert '(last available)' not in neuro(s)


def test_newer_dated_ever_field_wins_over_older_recent_field():
    s=imported(k='SBS Last 24 Hours: SBS 0 [11/09/2026 1500]\nLast SBS Ever: SBS -1 [11/09/2026 1530]')
    assert neuro(s).startswith('Sedation Monitoring\nSBS: -1 [11/09/2026 15:30]')


@pytest.mark.parametrize('hours, expected', [(-48,'0'),(-48.1,'None'),(0,'0')])
def test_actual_recording_time_controls_48_hour_boundary_without_invasive_mode(hours,expected):
    stamp=(NOW+timedelta(hours=hours)).strftime('%m/%d/%Y %H:%M')
    s=imported(k=f'SBS Last 24 Hours: SBS 0 [{stamp}]\nLast SBS Ever: SBS -1 [11/06/2026 08:00]', mode='')
    suffix = ' [' + stamp + ']' if expected == '0' else ''
    assert neuro(s).startswith('Sedation Monitoring\nSBS: ' + expected + suffix)


def test_blank_recent_uses_dated_zero_history_for_invasive_mode():
    s=imported(k='SBS Last 24 Hours:\nLast SBS Ever: SBS 0 [11/06/2026 08:00]')
    assert neuro(s).startswith('Sedation Monitoring\nSBS: 0 [11/06/2026 08:00]')
    assert s['sbs_observations']['last_available']['recorded_at']=='11/06/2026 08:00'


def test_historical_target_preserved_separate_from_observed_sbs():
    s=imported()
    assert s['sbs_observations']['last_available']['kind']=='target'
    assert 'SBS: -1' not in neuro(s)


def test_history_keeps_recording_time_when_supplied():
    s=imported(k='SBS Last 24 Hours:\nLast SBS Ever: SBS -2 [11/07/2026 08:00]')
    assert 'SBS: -2 [11/07/2026 08:00]' in neuro(s)


def test_multiple_dated_historical_rows_select_newest_not_lowest_score():
    s=imported(k='SBS Last 24 Hours:\nLast SBS Ever:\nSBS -3 [11/07/26 0800]\nSBS 1 [11/08/26 0900]\nSBS -1 [11/06/26 0800]')
    assert neuro(s).startswith('Sedation Monitoring\nSBS: 1 [11/08/2026 09:00]')


@pytest.mark.parametrize('historical', ['SBS 0 [11/10/2026 1000]', 'SBS 7', 'SBS <script>0</script>', 'SBS -1\nSBS 0'])
def test_future_invalid_and_unordered_history_not_used(historical):
    s=imported(k='SBS Last 24 Hours:\nLast SBS Ever: '+historical)
    assert neuro(s).startswith('Sedation Monitoring\nSBS: None')


def test_bad_historical_data_does_not_block_good_recent_value():
    s=imported(k='SBS Last 24 Hours: 0 [11/09/2026 15:00]\nLast SBS Ever: SBS <script>2</script>')
    assert neuro(s).startswith('Sedation Monitoring\nSBS: 0 [11/09/2026 15:00]')
    assert '<script>' not in json.dumps(s)


def test_unknown_legacy_mode_does_not_become_recognized_by_keyword_substring():
    s=imported(mode='Not Pressure Control')
    assert not recognized_vent_mode(s)


def test_failed_k_hides_both_recent_and_fallback_without_hiding_capd():
    old=imported()
    with display_clock(NOW):
        result=import_sections(old,block('k','SBS Last 24 Hours: SBS 99\nLast SBS Ever: SBS -1')+'\n'+block('y','CAPD: 9'),new_vault()['settings'])
    assert result.errors and 'k' in result.sheet['import_warnings']
    assert 'SBS' not in neuro(result.sheet) and 'CAPD: 9' in neuro(result.sheet)


def test_failed_respiratory_import_disables_fallback_but_not_recent_score():
    s=imported()
    s['import_warnings']['cd']=[{'bad': 'not used by the direct gate'}]
    assert sbs_display_rows(s,NOW)[0]['value']=='None'
    s['sbs_observations']['readings']=[{'value':'0','recorded_at':'11/09/2026 15:00','include':True}]
    assert sbs_display_rows(s,NOW)[0]['value']=='0 [11/09/2026 15:00]'


def test_clear_or_replace_c_d_removes_old_fallback_condition():
    original=imported()
    assert 'SBS target: -1 [11/06/2026 08:00]' in neuro(original)
    cleared=imported(k=None,mode='',old=original)
    assert neuro(cleared).startswith('Sedation Monitoring\nSBS: None')
    d_only=imported(k=None,mode=None,d='O2 Delivery Method: High flow nasal cannula\nO2 Flow Rate (L/min): 10 L/min',old=original)
    assert neuro(d_only).startswith('Sedation Monitoring\nSBS: None')
    assert 'SBS target: -1 [11/06/2026 08:00]' in neuro(original)


def test_k_only_update_uses_existing_mode_and_explicit_empty_k_clears_history():
    original=imported()
    s=imported(k='SBS Last 24 Hours:\nLast SBS Ever: SBS 0 [11/06/2026 08:00]',mode=None,old=original)
    assert neuro(s).startswith('Sedation Monitoring\nSBS: 0 [11/06/2026 08:00]')
    cleared=imported(k='Target Arousal Level:',mode=None,old=s)
    assert neuro(cleared).startswith('Sedation Monitoring\nSBS: None')


@pytest.mark.parametrize('mode,expected', [(PC,'0 [11/09/2026 15:00]'),('','None')])
def test_dated_score_expires_after_48_hours_only_without_invasive_mode(mode,expected):
    s=imported(k='SBS Last 24 Hours: SBS 0 [11/09/2026 15:00]\nLast SBS Ever: SBS -1 [11/06/2026 08:00]',mode=mode)
    before=deepcopy(s)
    assert neuro(s,NOW+timedelta(hours=49)).startswith('Sedation Monitoring\nSBS: '+expected)
    assert s==before


def test_saved_undated_legacy_target_is_not_given_an_invented_time():
    s=imported(k='Target Arousal Level:\nTarget Arousal Level (SBS): SBS -2')
    assert neuro(s).startswith('Sedation Monitoring\nSBS: None')
    assert s['neuro_vitals']['k'][0]['value']=='SBS -2'


def test_legacy_ventilation_record_does_not_require_new_mode_metadata():
    s=imported()
    s.pop('sbs_vent_mode')
    assert 'SBS target: -1 [11/06/2026 08:00]' in neuro(s)


def test_old_observation_history_can_supply_fallback_when_no_ever_field():
    s=imported(k='SBS observations:\nSBS: -2 [11/07/26 0800]\nSBS: 1 [11/08/26 0700]')
    assert neuro(s).startswith('Sedation Monitoring\nSBS: 1 [11/08/2026 07:00]')


def test_excluded_history_not_resurrected():
    s=imported()
    s['sbs_observations']['last_available']['include']=False
    assert neuro(s).startswith('Sedation Monitoring\nSBS: None')
    s['sbs_observations']['source_window']['include']=False
    assert 'SBS' not in neuro(s)


def test_order_is_one_sbs_then_wat_then_independent_capd_in_every_output():
    extra='\n'+block('y','CAPD: 7')+'\n'+block('l','WAT Score:\nWAT-1 total score (0-12): 2')
    s=imported(k='SBS Last 24 Hours:\nLast SBS Ever: SBS -1 [11/06/2026 08:00]',extra=extra)
    before=deepcopy(s)
    outputs=[handoff_text(s,NOW),without_style_tags(handoff_html(s,NOW))]
    for pdf in (handoff_pdf(s,NOW),handoffs_pdf([s],NOW)):
        outputs.append('\n'.join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages))
    for text in outputs:
        assert text.count('SBS: -1 [11/06/2026 08:00]')==1
        assert text.index('SBS: -1 [11/06/2026 08:00]')<text.index('WAT-1')<text.index('Neurobehavioral Monitoring')<text.index('CAPD: 7')
        assert 'Last SBS Ever' not in text
    assert s==before


def test_encrypted_roundtrip_and_migration_preserve_existing_data():
    old=new_vault(); old['schema']=31
    old['rooms']['P4102']=new_sheet('P4102')
    old['rooms']['P4102']['fields']['Neurologic']='Unchanged note'
    old['rooms']['P4102']['updated_at']='2026-11-09T15:00:00+00:00'
    before=deepcopy(old)
    key=generate_key()
    token=Fernet(key.encode()).encrypt(json.dumps(old).encode())
    loaded=open_vault(token,key)
    assert old==before and loaded['schema']==SCHEMA_VERSION==34
    assert loaded['rooms']==old['rooms'] and loaded['settings']==old['settings']
    loaded['rooms']['P4102']=imported(old=loaded['rooms']['P4102'])
    assert open_vault(seal_vault(loaded,key),key)==loaded


@pytest.mark.parametrize('field,value',[('value','99'),('value',-1),('recorded_at','yesterday'),('kind','made up'),('include','true')])
def test_historical_metadata_validation(field,value):
    row={'value':'-1','recorded_at':'','kind':'score','include':True};row[field]=value
    with pytest.raises(ValueError):validate_last_available(row)


def test_history_callback_validates_and_respects_room(app):
    open_room(app);ss=app.st.session_state
    ss['drafts']['P4102']=imported();before=deepcopy(ss['drafts']['P4102'])
    ss['history_test']='0'
    app.sbs_history_change('P4104','value','history_test')
    assert ss['drafts']['P4102']==before
    app.sbs_history_change('P4102','value','history_test')
    assert ss['drafts']['P4102']['sbs_observations']['last_available']['value']=='0'
    ss['history_test']='99'
    app.sbs_history_change('P4102','value','history_test')
    assert ss['history_test']=='0'


def test_clearing_ventilator_in_editor_disables_fallback(app):
    open_room(app);ss=app.st.session_state;ss['drafts']['P4102']=imported()
    app.clear_ventilation()
    assert neuro(ss['drafts']['P4102']).startswith('Sedation Monitoring\nSBS: None')


def test_remove_pressure_device_also_disables_mode_gate(app):
    open_room(app);ss=app.st.session_state
    ss['drafts']['P4102']=imported(mode='Bilevel Non Invasive Ventilation',d='Total Inspiratory Pressure (cm H2O): 12 cmH20\nExpiratory Positive Airway Pressure (EPAP) (cmH20): 6 cmH20')
    app.remove_support_device('P4102','BiPAP')
    assert neuro(ss['drafts']['P4102']).startswith('Sedation Monitoring\nSBS: None')


def test_programmatic_respiratory_replacement_clears_history_gate():
    s=imported()
    updated=apply_respiratory(s,None,[])
    assert neuro(updated).startswith('Sedation Monitoring\nSBS: None')


def test_newest_known_old_observation_wins_over_still_older_ever_value():
    s=imported(k='SBS Last 24 Hours: SBS 0 [11/08/2026 08:00]\nLast SBS Ever: SBS -1 [11/07/2026 10:00]')
    assert neuro(s).startswith('Sedation Monitoring\nSBS: 0 [11/08/2026 08:00]')


def test_historical_record_does_not_use_window_report_time_as_observation_time():
    s=imported(k='SBS Last 24 Hours: SBS 0')
    before=deepcopy(s)
    result=neuro(s,NOW+timedelta(hours=25))
    assert result.startswith('Sedation Monitoring\nSBS: None')
    assert '2026' not in result and s==before
