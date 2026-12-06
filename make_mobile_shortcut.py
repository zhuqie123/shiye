"""生成可通过 AirDrop 安装的共享表单快捷指令。签名模板不包含配对密钥。"""
import plistlib
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

BASE = Path(__file__).resolve().parent


def action(name, **params):
    return dict(WFWorkflowActionIdentifier='is.workflow.actions.' + name,
                WFWorkflowActionParameters=params)


def token(value):
    return {'WFSerializationType':'WFTextTokenString','Value':{
        'string':'\ufffc','attachmentsByRange':{'{0, 1}':value}}}


def main():
    uid = str(uuid4()).upper()
    first = token({'Type':'ActionOutput','OutputUUID':uid,'OutputName':'列表项目'})
    result_id=str(uuid4()).upper()
    actions = [
        action('detect.link', WFInput={'Value':{'Type':'ExtensionInput'},'WFSerializationType':'WFTextTokenAttachment'}),
        action('getitemfromlist',WFItemSpecifier='First Item',UUID=uid),
        action('url',WFURLActionURL='http://example.invalid/share'),
        action('downloadurl',WFHTTPMethod='POST',WFHTTPBodyType='JSON',UUID=result_id,WFJSONValues={
            'Value':{'WFDictionaryFieldValueItems':[{
                'WFItemType':0,'WFKey':{'Value':{'string':'text'},'WFSerializationType':'WFTextTokenString'},
                'WFValue':first}]},'WFSerializationType':'WFDictionaryFieldValue'}),
        action('showresult',Text=token({'Type':'ActionOutput','OutputUUID':result_id,'OutputName':'URL 的内容'}))
    ]
    workflow=dict(WFWorkflowClientVersion='3030',WFWorkflowMinimumClientVersion=900,
        WFWorkflowIcon={'WFWorkflowIconStartColor':463140863,'WFWorkflowIconGlyphNumber':59511},
        WFWorkflowTypes=['ActionExtension'],WFWorkflowInputContentItemClasses=[
            'WFURLContentItem','WFStringContentItem','WFSafariWebPageContentItem'],
        WFWorkflowActions=actions,WFWorkflowImportQuestions=[{
            'Category':'Parameter','ActionIndex':2,'ParameterKey':'WFURLActionURL',
            'Text':'粘贴 Mac 上「手机配对地址.txt」中的整行地址','DefaultValue':''}])
    with TemporaryDirectory() as tmp:
        source=Path(tmp)/'存到拾页.shortcut'
        source.write_bytes(plistlib.dumps(workflow))
        subprocess.run(['shortcuts','sign','--mode','anyone','-i',str(source),'-o',str(BASE/'存到拾页.shortcut')],check=True)


if __name__=='__main__':
    main()
