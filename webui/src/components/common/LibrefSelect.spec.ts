import { mount } from '@vue/test-utils';
import { ElSelect } from 'element-plus';
import { describe, expect, it } from 'vitest';
import LibrefSelect from './LibrefSelect.vue';

describe('LibrefSelect', () => {
  it('centers a fit-to-input dropdown panel under the input', async () => {
    const wrapper = mount(LibrefSelect, {
      props: { modelValue: 'pypi' },
    });
    const select = wrapper.findComponent(ElSelect);
    expect(select.exists()).toBe(true);
    expect(select.props('placement')).toBe('bottom');
    expect(select.props('fallbackPlacements')).toEqual(['bottom', 'top', 'right', 'left']);
    expect(select.props('fitInputWidth')).toBe(true);
    await wrapper.unmount();
  });
});
