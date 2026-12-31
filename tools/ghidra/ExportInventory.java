import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.*;
import ghidra.program.model.address.*;
import java.io.*;

public class ExportInventory extends GhidraScript {
    public void run() throws Exception {
        String outDir = getScriptArgs().length > 0 ? getScriptArgs()[0] : "decomp/out";
        new File(outDir).mkdirs();
        FunctionManager fm = currentProgram.getFunctionManager();
        PrintWriter fw = new PrintWriter(new FileWriter(new File(outDir, "functions.tsv")));
        fw.println("entry\tname\tsize\tparam_count\tcall_count");
        int nf = 0;
        for (Function f : fm.getFunctions(true)) {
            if (f.isExternal()) continue;
            int calls = 0;
            InstructionIterator it = currentProgram.getListing().getInstructions(f.getBody(), true);
            while (it.hasNext()) {
                Instruction ins = it.next();
                if (ins.getFlowType().isCall()) calls++;
            }
            fw.println(f.getEntryPoint() + "\t" + f.getName() + "\t" + f.getBody().getNumAddresses()
                + "\t" + f.getParameterCount() + "\t" + calls);
            nf++;
        }
        fw.close();
        PrintWriter sw = new PrintWriter(new FileWriter(new File(outDir, "strings.tsv")));
        sw.println("address\tvalue");
        DataIterator di = currentProgram.getListing().getDefinedData(true);
        int ns = 0;
        while (di.hasNext()) {
            Data d = di.next();
            if (d.getValue() instanceof String) {
                String s = ((String) d.getValue()).replace("\n", "\\n").replace("\t", "\\t");
                sw.println(d.getAddress() + "\t" + s);
                ns++;
            }
        }
        sw.close();
        PrintWriter mw = new PrintWriter(new FileWriter(new File(outDir, "blocks.tsv")));
        for (MemoryBlock b : currentProgram.getMemory().getBlocks()) {
            mw.println(b.getName() + "\t" + b.getStart() + "\t" + b.getEnd() + "\t" + b.getSize() + "\t" + b.isExecute() + "\t" + b.isWrite());
        }
        mw.close();
        println("ExportInventory: functions=" + nf + " strings=" + ns);
    }
}
