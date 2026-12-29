<template>
	<cl-crud ref="Crud">
		<cl-row>
			<cl-refresh-btn />
			<cl-add-btn v-if="!isSuperAdmin" />
			<cl-multi-delete-btn v-if="!isSuperAdmin" />
			<cl-flex1 />
			<cl-search-key placeholder="搜索手机号" />
		</cl-row>

		<cl-row>
			<cl-table ref="Table" />
		</cl-row>

		<cl-row>
			<cl-flex1 />
			<cl-pagination />
		</cl-row>

		<cl-upsert ref="Upsert" />
	</cl-crud>
</template>

<script lang="ts" setup>
defineOptions({
	name: 'biz-employee'
});

import { useCrud, useTable, useUpsert } from '@cool-vue/crud';
import { useCool } from '/@/cool';
import { useBase } from '/$/base';
import { computed } from 'vue';

const { service } = useCool();
const { user } = useBase();

const isSuperAdmin = computed(() => user.info?.username === 'admin');

const employeeService = {
	page: (data: any) => service.request({ url: '/admin/biz/employee/page', method: 'POST', data }),
	list: (data: any) => service.request({ url: '/admin/biz/employee/list', method: 'POST', data }),
	info: (data: any) => service.request({ url: '/admin/biz/employee/info', params: data }),
	add: (data: any) => service.request({ url: '/admin/biz/employee/add', method: 'POST', data }),
	update: (data: any) => service.request({ url: '/admin/biz/employee/update', method: 'POST', data }),
	delete: (data: any) => service.request({ url: '/admin/biz/employee/delete', method: 'POST', data })
};

useCrud(
	{
		service: employeeService
	},
	app => {
		app.refresh();
	}
);

const Table = useTable({
	columns: [
		{
			type: 'selection',
			width: 60
		},
		{
			label: 'ID',
			prop: 'id',
			minWidth: 80
		},
		{
			label: '手机号',
			prop: 'phone',
			minWidth: 140
		},
		{
			label: '备注',
			prop: 'remark',
			minWidth: 220,
			showOverflowTooltip: true
		},
		{
			label: '创建时间',
			prop: 'createTime',
			minWidth: 170,
			sortable: 'desc'
		},
		{
			type: 'op'
		}
	]
});

const Upsert = useUpsert({
	dialog: {
		width: '560px'
	},
	items: [
		{
			prop: 'phone',
			label: '手机号',
			required: true,
			component: {
				name: 'el-input',
				props: {
					maxlength: 11,
					placeholder: '请输入11位手机号'
				}
			},
			rules: [
				{
					pattern: /^1\d{10}$/,
					message: '手机号格式不正确',
					trigger: 'blur'
				}
			]
		},
		{
			prop: 'remark',
			label: '备注',
			component: {
				name: 'el-input',
				props: {
					type: 'textarea',
					rows: 3,
					maxlength: 255,
					showWordLimit: true
				}
			}
		}
	]
});
</script>
