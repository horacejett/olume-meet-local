<template>
	<cl-crud ref="Crud">
		<cl-row>
			<cl-refresh-btn />
			<cl-add-btn />
			<cl-multi-delete-btn />
			<cl-flex1 />
			<cl-search ref="Search" />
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
	name: 'biz-tenant-compute-box'
});

import { computed } from 'vue';
import { useCrud, useSearch, useTable, useUpsert } from '@cool-vue/crud';
import { useCool } from '/@/cool';
import { useBase } from '/$/base';

const { service } = useCool();
const { user } = useBase();

const isSuperAdmin = computed(() => user.info?.username === 'admin');

const Table = useTable({
	columns: [
		{ type: 'selection', width: 60 },
		{ label: 'ID', prop: 'id', minWidth: 80 },
		{ label: '租户ID', prop: 'tenantId', minWidth: 120 },
		{ label: '盒子UUID', prop: 'boxUuid', minWidth: 260 },
		{ label: '密钥', prop: 'boxSecret', minWidth: 160 },
		{
			label: '状态',
			prop: 'status',
			minWidth: 120,
			dict: [
				{ label: '禁用', value: 0, type: 'danger' },
				{ label: '启用', value: 1, type: 'success' }
			]
		},
		{ label: '备注', prop: 'remark', minWidth: 200, showOverflowTooltip: true },
		{ label: '创建时间', prop: 'createTime', minWidth: 170, sortable: 'desc' },
		{ label: '更新时间', prop: 'updateTime', minWidth: 170, sortable: 'custom' },
		{ type: 'op', width: 220 }
	]
});

const upsertItems: any[] = [
	{
		label: '盒子UUID',
		prop: 'boxUuid',
		required: true,
		component: {
			name: 'el-input',
			props: { maxlength: 64 }
		}
	},
	{
		label: '密钥',
		prop: 'boxSecret',
		component: {
			name: 'el-input',
			props: {
				maxlength: 255,
				placeholder: '新增时必填，编辑时留空表示不修改'
			}
		}
	},
	{
		label: '状态',
		prop: 'status',
		value: 1,
		component: {
			name: 'el-radio-group',
			options: [
				{ label: '禁用', value: 0 },
				{ label: '启用', value: 1 }
			]
		}
	},
	{
		label: '备注',
		prop: 'remark',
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
];

const Upsert = useUpsert({
	dialog: {
		width: '680px'
	},
	props: {
		labelWidth: '110px'
	},
	items: upsertItems
});

const Search = useSearch({
	items: [
		{
			label: '盒子UUID',
			prop: 'boxUuid',
			component: { name: 'el-input' }
		},
		{
			label: '状态',
			prop: 'status',
			component: {
				name: 'el-select',
				options: [
					{ label: '全部', value: '' },
					{ label: '禁用', value: 0 },
					{ label: '启用', value: 1 }
				]
			}
		},
		...(isSuperAdmin.value
			? [
					{
						label: '租户ID',
						prop: 'tenantId',
						component: {
							name: 'el-input-number',
							props: { min: 1, controlsPosition: 'right' }
						}
					}
			  ]
			: [])
	]
});

useCrud(
	{
		service: service.biz.tenantComputeBox
	},
	app => {
		app.refresh();
	}
);
</script>
